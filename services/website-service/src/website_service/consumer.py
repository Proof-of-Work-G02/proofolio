"""Consume profile.ready and keep the generation lease and SQS visibility alive."""

import json
import logging
from collections.abc import Callable, Mapping
from threading import Event, Thread
from typing import Any
from uuid import UUID

from jsonschema import ValidationError as SchemaError
from proofolio_contracts.models import (
    ErrorCode,
    ProfileReady,
    TemplateManifest,
    UnifiedProfile,
    WebsiteDraft,
)
from proofolio_worker.errors import PermanentError, TransientError
from proofolio_worker.logging import log_context
from pydantic import ValidationError

from website_service.generation import (
    LEASE_DURATION,
    Claim,
    GeneratedDraft,
    GenerationStore,
    RejectedProfile,
)
from website_service.metrics import timed
from website_service.validation import validator

logger = logging.getLogger(__name__)
Generator = Callable[[UnifiedProfile, TemplateManifest], WebsiteDraft]
LEASE_SECONDS = int(LEASE_DURATION.total_seconds())
RENEW_INTERVAL = 60.0


class ProfileReadyConsumer:
    def __init__(
        self,
        store: GenerationStore,
        sqs: Any,
        queue_url: str,
        dlq_url: str,
        templates: Mapping[str, TemplateManifest],
        generate_draft: Generator,
    ) -> None:
        self.store = store
        self.sqs = sqs
        self.queue_url = queue_url
        self.dlq_url = dlq_url
        self.templates = templates
        self.generate_draft = generate_draft

    def run_once(self) -> bool:
        messages = self.sqs.receive_message(
            QueueUrl=self.queue_url, MaxNumberOfMessages=1, WaitTimeSeconds=10
        ).get("Messages", [])
        for message in messages:
            with timed("website-generation") as result:
                self.handle(message["Body"], message["ReceiptHandle"], message["MessageId"])
                result["outcome"] = "handled"
        return bool(messages)

    def handle(self, body: str, receipt_handle: str, message_id: str) -> None:
        try:
            payload = json.loads(body)
            validator("events/profile.ready").validate(payload)
            event = ProfileReady.model_validate(payload)
            # Wire IDs are opaque strings. The Core database stores UUIDs.
            for value in (event.jobId, event.userId, event.profileId):
                UUID(value)
        except (ValueError, SchemaError):
            logger.warning("Invalid profile.ready delivery", extra={"messageId": message_id})
            return  # The source queue's configured redrive policy handles poison.

        with log_context(jobId=event.jobId, eventId=str(event.eventId)):
            try:
                claim = self.store.claim(event)
            except RejectedProfile:
                logger.warning("Profile, job and owner did not match")
                self.sqs.send_message(QueueUrl=self.dlq_url, MessageBody=body)
            else:
                if isinstance(claim, int):
                    self._visibility(receipt_handle, claim)
                    return
                if claim is not None and not self._generate(event, claim, receipt_handle):
                    return
            self.sqs.delete_message(QueueUrl=self.queue_url, ReceiptHandle=receipt_handle)

    def _visibility(self, receipt_handle: str, seconds: int) -> None:
        self.sqs.change_message_visibility(
            QueueUrl=self.queue_url, ReceiptHandle=receipt_handle, VisibilityTimeout=seconds
        )

    def _extend_visibility(self, receipt_handle: str) -> None:
        try:
            self._visibility(receipt_handle, LEASE_SECONDS)
        except Exception:
            logger.warning("Could not extend generation message visibility")

    def _generate(self, event: ProfileReady, claim: Claim, receipt_handle: str) -> bool:
        lease = claim.lease
        stop = Event()

        def renew() -> None:
            nonlocal lease
            with log_context(
                jobId=event.jobId, eventId=str(event.eventId), websiteId=str(claim.lease.website_id)
            ):
                while not stop.wait(RENEW_INTERVAL):
                    try:
                        renewed = self.store.renew(lease)
                    except Exception:
                        logger.warning("Could not renew generation lease")
                        continue
                    if renewed is None:
                        return
                    lease = renewed
                    self._extend_visibility(receipt_handle)

        with log_context(websiteId=str(lease.website_id)):
            heartbeat = Thread(target=renew, name="generation-lease")
            heartbeat.start()
            try:
                self._extend_visibility(receipt_handle)
                result = self._draft(event, claim)
            finally:
                stop.set()
                heartbeat.join()

            saved = self.store.finish(lease, event, result)
            if not saved:
                logger.info("Generation lease lost before persistence")
            return saved

    def _draft(self, event: ProfileReady, claim: Claim) -> GeneratedDraft | ErrorCode:
        try:
            manifest = self.templates[event.templateId]
            validator("profile/unified-profile").validate(claim.profile_data)
            profile = UnifiedProfile.model_validate(claim.profile_data)
        except (KeyError, SchemaError, ValidationError):
            logger.error("Could not load a valid profile and template for generation")
            return ErrorCode.INTERNAL_ERROR

        try:
            draft = self.generate_draft(profile, manifest).model_dump(
                mode="json", exclude_none=True
            )
            validator("website/website-draft").validate(draft)
        except (SchemaError, ValidationError):
            code = ErrorCode.AI_OUTPUT_INVALID
        except PermanentError as exc:
            code = exc.code
        except TransientError:
            code = ErrorCode.AI_PROVIDER_UNAVAILABLE
        except Exception:
            code = ErrorCode.INTERNAL_ERROR
        else:
            return GeneratedDraft(
                template_version=manifest.version,
                content={"schemaVersion": draft["schemaVersion"], "content": draft["content"]},
            )

        logger.warning("Website draft generation failed", extra={"errorCode": code})
        return code
