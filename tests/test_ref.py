import pytest

from harbor_oci_client._ref import parse_ref


class TestParseRef:
    def test_standard_ref(self):
        ref = parse_ref("imgrepo.damit.hu/supernova/iris-osl:v3")
        assert ref.host == "imgrepo.damit.hu"
        assert ref.repository == "supernova/iris-osl"
        assert ref.reference == "v3"
        assert ref.project == "supernova"
        assert ref.repo_name == "iris-osl"

    def test_digest_reference(self):
        digest = "sha256:abc123def456"
        ref = parse_ref(f"imgrepo.damit.hu/supernova/iris-osl:{digest}")
        assert ref.reference == digest

    def test_complex_tag(self):
        ref = parse_ref("registry.example.com/project/my-repo:v1.2.3-rc1")
        assert ref.host == "registry.example.com"
        assert ref.repository == "project/my-repo"
        assert ref.reference == "v1.2.3-rc1"
        assert ref.project == "project"
        assert ref.repo_name == "my-repo"

    def test_host_with_port(self):
        ref = parse_ref("localhost:5000/myproject/myrepo:latest")
        assert ref.host == "localhost:5000"
        assert ref.repository == "myproject/myrepo"
        assert ref.reference == "latest"

    def test_frozen_dataclass(self):
        ref = parse_ref("imgrepo.damit.hu/supernova/iris-osl:v3")
        with pytest.raises(AttributeError):
            ref.host = "other"  # type: ignore[misc]

    def test_missing_tag_raises(self):
        with pytest.raises(ValueError, match="Invalid harbor_ref format"):
            parse_ref("imgrepo.damit.hu/supernova/iris-osl")

    def test_missing_repo_raises(self):
        with pytest.raises(ValueError, match="Invalid harbor_ref format"):
            parse_ref("imgrepo.damit.hu:v3")

    def test_bare_host_raises(self):
        with pytest.raises(ValueError, match="Invalid harbor_ref format"):
            parse_ref("imgrepo.damit.hu")

    def test_empty_string_raises(self):
        with pytest.raises(ValueError, match="Invalid harbor_ref format"):
            parse_ref("")

    def test_single_path_segment_raises(self):
        with pytest.raises(ValueError, match="Invalid repository"):
            parse_ref("imgrepo.damit.hu/onlyone:v1")
