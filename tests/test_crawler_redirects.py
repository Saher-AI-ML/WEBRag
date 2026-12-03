from src import crawler


class Response:
    def __init__(self, status, headers=None):
        self.status_code = status
        self.headers = headers or {}

    @property
    def is_redirect(self):
        return self.status_code in (301, 302, 303, 307, 308)


class Client:
    def __init__(self):
        self.calls = []

    def get(self, url, headers=None):
        self.calls.append(url)
        if len(self.calls) == 1:
            return Response(302, {"location": "http://127.0.0.1/private"})
        return Response(200)


def test_redirect_target_is_revalidated(monkeypatch):
    validated = []

    def validate(url):
        validated.append(url)
        if "127.0.0.1" in url:
            raise crawler.UnsafeURLError("private address")
        return url

    monkeypatch.setattr(crawler, "validate_url", validate)
    client = Client()
    try:
        crawler.safe_get(client, "https://example.test/")
    except crawler.UnsafeURLError:
        pass
    else:
        raise AssertionError("unsafe redirect should be rejected")
    assert validated == ["https://example.test/", "http://127.0.0.1/private"]
    assert client.calls == ["https://example.test/"]
