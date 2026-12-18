from typing import Any
from unittest.mock import MagicMock

from website_service.publisher import S3SiteStorage


def test_delete_removes_the_index_first_and_only_this_slug() -> None:
    client: Any = MagicMock()
    client.get_paginator.return_value.paginate.return_value = [
        {"Contents": [{"Key": "alex/assets/a.css"}]},
        {},
    ]
    S3SiteStorage(client, "sites").delete("alex")
    assert [call.kwargs["Key"] for call in client.delete_object.call_args_list] == [
        "alex/index.html",
        "alex/assets/a.css",
    ]
    client.get_paginator.return_value.paginate.assert_called_once_with(
        Bucket="sites", Prefix="alex/"
    )
