from harbor_oci_client.exceptions import (
    ArtifactNotFoundError,
    HarborAPIError,
    HarborAuthError,
    HarborConnectionError,
    HarborError,
)


class TestExceptionHierarchy:
    def test_all_inherit_from_harbor_error(self):
        assert issubclass(HarborConnectionError, HarborError)
        assert issubclass(HarborAuthError, HarborError)
        assert issubclass(ArtifactNotFoundError, HarborError)
        assert issubclass(HarborAPIError, HarborError)

    def test_harbor_error_is_exception(self):
        assert issubclass(HarborError, Exception)

    def test_harbor_error_fields(self):
        err = HarborError("something broke", status_code=500)
        assert err.detail == "something broke"
        assert err.status_code == 500
        assert str(err) == "something broke"

    def test_harbor_error_no_status(self):
        err = HarborError("oops")
        assert err.status_code is None

    def test_connection_error_no_status(self):
        err = HarborConnectionError("DNS failure")
        assert err.status_code is None
        assert err.detail == "DNS failure"

    def test_auth_error_default_status(self):
        err = HarborAuthError("bad creds")
        assert err.status_code == 401

    def test_auth_error_custom_status(self):
        err = HarborAuthError("forbidden", status_code=403)
        assert err.status_code == 403

    def test_artifact_not_found_carries_ref(self):
        ref = "imgrepo.damit.hu/supernova/iris-osl:v3"
        err = ArtifactNotFoundError(ref)
        assert err.harbor_ref == ref
        assert err.status_code == 404
        assert ref in err.detail

    def test_api_error_requires_status(self):
        err = HarborAPIError("unexpected 418", status_code=418)
        assert err.status_code == 418

    def test_catchable_as_harbor_error(self):
        with_ref = "imgrepo.damit.hu/supernova/test:v1"
        errors = [
            HarborConnectionError("timeout"),
            HarborAuthError("nope"),
            ArtifactNotFoundError(with_ref),
            HarborAPIError("weird", status_code=502),
        ]
        for err in errors:
            try:
                raise err
            except HarborError as caught:
                assert caught is err
