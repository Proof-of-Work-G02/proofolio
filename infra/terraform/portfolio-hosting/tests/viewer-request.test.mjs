import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { runInNewContext } from "node:vm";

const domain = "sites.example.test";
const originId = "published-portfolios";
const fields = JSON.parse(readFileSync(new URL(
    "../../../../contracts/schemas/common/fields.schema.json", import.meta.url,
), "utf8"));
const template = readFileSync(new URL("../functions/viewer-request.js.tftpl", import.meta.url), "utf8");
const parameters = { domain, origin_id: originId, slug_pattern: fields.$defs.slug.pattern };
const source = template
    .replace('${domain}', JSON.stringify(parameters.domain))
    .replace('${origin_id}', JSON.stringify(parameters.origin_id))
    .replace('${slug_pattern}', JSON.stringify(parameters.slug_pattern));

function loadHandler(fetch) {
    const importLine = 'import cf from "cloudfront";';
    assert.ok(source.startsWith(importLine));
    // The deployed import is built in to CloudFront. Node supplies a stub instead.
    return runInNewContext(source.slice(importLine.length) + "\n({ handler, RESERVED_SLUGS });", {
        cf: { fetch },
    });
}

function event(slug = "mara", uri = "/", method = "GET") {
    return {
        request: {
            method,
            uri,
            headers: { host: { value: `${slug}.${domain}` } },
            cookies: {},
            querystring: {},
        },
    };
}

function fixture(status = 200) {
    const calls = [];
    const { handler, RESERVED_SLUGS } = loadHandler(async (path, options) => {
        calls.push({ path, ...options });
        return { status };
    });
    return { handler, calls, RESERVED_SLUGS };
}

function expectError(response, status) {
    assert.equal(response.statusCode, status);
    assert.equal(response.headers["cache-control"].value, "no-store");
    assert.equal(response.uri, undefined);
}

test("routes root, explicit index and HEAD without a separate index check", async () => {
    const { handler, calls } = fixture();
    for (const [uri, method] of [["/", "GET"], ["/index.html", "HEAD"]]) {
        const result = await handler(event("mara", uri, method));
        assert.equal(result.uri, "/mara/index.html");
        assert.equal(result.method, method);
    }
    assert.deepEqual(calls, []);
});

test("routes assets, decoded ASCII names and nested directory indexes", async () => {
    const { handler, calls } = fixture();
    for (const [uri, expected] of [
        ["/assets/style.css", "/mara/assets/style.css"],
        ["/assets/%66ont.woff2", "/mara/assets/font.woff2"],
        ["/projects/", "/mara/projects/index.html"],
        ["/projects", "/mara/projects"],
    ]) {
        const result = await handler(event("mara", uri, "HEAD"));
        assert.equal(result.uri, expected);
        assert.equal(result.method, "HEAD");
    }
    assert.deepEqual(calls, Array(4).fill({ path: "/mara/index.html", originId, method: "HEAD" }));
});

test("uses the viewer slug to isolate common paths, including apparent tenant prefixes", async () => {
    const { handler, calls } = fixture();
    assert.equal((await handler(event("mara", "/assets/style.css"))).uri, "/mara/assets/style.css");
    assert.equal((await handler(event("alex", "/assets/style.css"))).uri, "/alex/assets/style.css");
    assert.equal((await handler(event("mara", "/alex/index.html"))).uri, "/mara/alex/index.html");
    assert.deepEqual(calls.map(({ path }) => path), ["/mara/index.html", "/alex/index.html", "/mara/index.html"]);
});

test("accepts BE-20 slug boundaries and BE-22 authority port syntax", async () => {
    const { handler } = fixture();
    for (const slug of ["a", "7", "a-b", "z".repeat(63)]) {
        assert.equal((await handler(event(slug))).uri, `/${slug}/index.html`);
    }
    const request = event();
    request.request.headers.host.value += ":443";
    assert.equal((await handler(request)).uri, "/mara/index.html");
});

test("rejects BE-20 reserved slugs and keeps the edge list in parity", async () => {
    const publisherSlugs = readFileSync(new URL(
        "../../../../services/website-service/src/website_service/slugs.py", import.meta.url,
    ), "utf8");
    const names = [...publisherSlugs.matchAll(/^\s*"([a-z0-9-]+)",\s*$/gm)].map((match) => match[1]);
    const { handler, RESERVED_SLUGS, calls } = fixture();
    assert.deepEqual([...RESERVED_SLUGS].sort(), names.sort());
    for (const name of names) {
        expectError(await handler(event(name, "/assets/style.css")), 404);
    }
    assert.deepEqual(calls, []);
});

test("rejects missing or duplicate hosts and invalid authorities before calling S3", async () => {
    const { handler, calls } = fixture();
    for (const host of [
        undefined, { value: `mara.${domain}`, multiValue: [{ value: `mara.${domain}` }, { value: `alex.${domain}` }] },
        ...[domain, "unrelated.cloudfront.net", `mara.${domain}.`, `mara.${domain}.example.org`,
            `child.mara.${domain}`, `mara.${domain}:`, `mara.${domain}:0`, `mara.${domain}:65536`,
            `mara.${domain}:+443`, `mara.${domain}:443:80`, `mara.${domain},alex.${domain}`, `mara.${domain}:443\n`,
            `Mara.${domain}`, `-mara.${domain}`, `mara-.${domain}`, `mar_a.${domain}`, `${"a".repeat(64)}.${domain}`,
        ].map((value) => ({ value })),
    ]) {
        const request = event("mara", "/assets/style.css");
        request.request.headers.host = host;
        expectError(await handler(request), 404);
    }
    assert.deepEqual(calls, []);
});

test("rejects noncanonical paths and encodings before calling S3", async () => {
    const { handler, calls } = fixture();
    for (const path of [
        "assets/file.css", "//assets/file.css", "/assets//file.css", "/./index.html", "/../alex/index.html",
        "/%2e%2e/alex/index.html", "/assets%2fstyle.css", "/assets%2Fstyle.css", "/assets\\style.css",
        "/assets%5cstyle.css", "/%252e%252e/alex/index.html", "/bad%", "/%C0%AF", "/é.css", "/a%00.css",
        "/a\n", "/a?key=other", "/a#outside",
    ]) {
        expectError(await handler(event("mara", path)), 400);
    }
    assert.deepEqual(calls, []);
});

test("enforces the S3 key limit after decoding and expanding the directory index", async () => {
    const slug = "z".repeat(63);
    const directory = "/" + "a".repeat(949) + "/";
    const { handler, calls } = fixture();
    expectError(await handler(event(slug, directory.slice(0, -1) + "b/")), 400);
    assert.deepEqual(calls, []);

    const encodedDirectory = directory.replace(/a/g, "%61");
    const result = await handler(event(slug, encodedDirectory));
    assert.equal(result.uri, `/${slug}${directory}index.html`);
    assert.equal(Buffer.byteLength(result.uri.slice(1)), 1024);
    assert.deepEqual(calls, [{ path: `/${slug}/index.html`, originId, method: "HEAD" }]);
});

test("allows only GET and HEAD and never probes S3 for rejected methods", async () => {
    const { handler, calls } = fixture();
    for (const method of ["POST", "PUT", "DELETE", "OPTIONS"]) {
        const response = await handler(event("mara", "/assets/style.css", method));
        expectError(response, 405);
        assert.equal(response.headers.allow.value, "GET, HEAD");
    }
    assert.deepEqual(calls, []);
});

test("keeps viewer authorization, cookies and query out of both origin requests", async () => {
    const { handler, calls } = fixture();
    const request = event("mara", "/assets/style.css");
    request.request.headers.authorization = { value: "test-authorization" };
    request.request.cookies.pf_session = { value: "test-session" };
    request.request.querystring.versionId = { value: "test-version" };
    const response = await handler(request);
    assert.equal(response.headers.authorization, undefined);
    assert.deepEqual(Object.keys(response.cookies), []);
    assert.deepEqual(Object.keys(response.querystring), []);
    assert.deepEqual(calls, [{ path: "/mara/index.html", originId, method: "HEAD" }]);
});

test("keeps partially uploaded assets private when the root index is missing", async () => {
    for (const status of [403, 404]) {
        const { handler, calls } = fixture(status);
        expectError(await handler(event("mara", "/assets/style.css")), 404);
        assert.deepEqual(calls, [{ path: "/mara/index.html", originId, method: "HEAD" }]);
    }
});

test("fails closed on unexpected origin statuses, timeouts and network errors", async () => {
    for (const status of [204, 301, 429, 500, 503]) {
        const { handler, calls } = fixture(status);
        expectError(await handler(event("mara", "/assets/style.css")), 503);
        assert.equal(calls.length, 1);
    }
    for (const name of ["TimeoutError", "TypeError"]) {
        const { handler } = loadHandler(async () => { throw Object.assign(new Error("origin failed"), { name }); });
        expectError(await handler(event("mara", "/assets/style.css")), 503);
    }
});
