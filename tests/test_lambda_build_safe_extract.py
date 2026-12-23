import io
import tarfile
from unittest import mock

import pytest
from taskcat._lambda_build import LambdaBuild
from taskcat.exceptions import TaskCatException


def _tar_bytes(members):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tar:
        for name, kind, linkname in members:
            info = tarfile.TarInfo(name)
            if kind == "file":
                data = b"x"
                info.size = len(data)
                tar.addfile(info, io.BytesIO(data))
                continue
            if kind == "dir":
                info.type = tarfile.DIRTYPE
                info.mode = 0o755
            elif kind == "symlink":
                info.type = tarfile.SYMTYPE
                info.linkname = linkname
            elif kind == "hardlink":
                info.type = tarfile.LNKTYPE
                info.linkname = linkname
            tar.addfile(info)
    return buf.getvalue()


def _run_extract(tmp_path, members):
    package_path = tmp_path / "packages" / "my_function"
    container = mock.Mock()
    container.wait.return_value = {"StatusCode": 0}
    container.logs.return_value = b""
    container.get_archive.return_value = (iter([_tar_bytes(members)]), {})
    builder = LambdaBuild.__new__(LambdaBuild)
    builder._docker = mock.Mock()
    builder._docker.containers.run.return_value = container
    builder._docker_extract("tag", package_path)
    return package_path


@pytest.fixture(params=["data_filter", "fallback"])
def extraction_mode(request, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    if request.param == "fallback":
        monkeypatch.delattr(tarfile, "data_filter", raising=False)
        # Simulate interpreters without filters, including their extraction default.
        # Python 3.14 otherwise tries to call the deleted data_filter.
        monkeypatch.setattr(
            tarfile.TarFile,
            "extraction_filter",
            staticmethod(tarfile.fully_trusted_filter),
        )
    return request.param


@pytest.mark.parametrize(
    "members",
    [
        pytest.param([("../my_function-evil/x", "file", None)], id="sibling-dir"),
        pytest.param(
            [("/abs/packages/my_function-evil/x", "file", None)], id="absolute-name"
        ),
        pytest.param([("link", "symlink", "/tmp")], id="absolute-symlink"),
        pytest.param([("link", "symlink", "../../x")], id="relative-symlink-out"),
        pytest.param([("hl", "hardlink", "../../etc/x")], id="hardlink-out"),
        pytest.param(
            [
                ("alias", "symlink", "."),
                ("alias/escape", "symlink", ".."),
                ("alias/escape/escaped", "file", None),
            ],
            id="chained-symlink",
        ),
    ],
)
@pytest.mark.usefixtures("extraction_mode")
def test_rejects_unsafe_members(tmp_path, members):
    # A symlinked parent makes alias/escape point outside the destination even
    # after data_filter normalizes link targets on newer Python patch releases.
    with pytest.raises(TaskCatException):
        _run_extract(tmp_path, members)
    assert not (tmp_path / "packages" / "my_function-evil").exists()
    assert not (tmp_path / "packages" / "escaped").exists()


def test_link_target_chain_stays_contained(tmp_path, extraction_mode):
    # A link whose target passes through an earlier link before "..". Older
    # data filters and the fallback reject it. Newer data filters write a
    # normalized link that stays inside. Both are safe, so check the outcome.
    target = tmp_path / "packages" / "my_function"
    try:
        _run_extract(
            tmp_path,
            [
                ("output", "dir", None),
                ("x", "symlink", "."),
                ("a", "symlink", "x/x/x/../.."),
                ("a/escaped", "file", None),
            ],
        )
    except TaskCatException:
        pass
    else:
        assert (target / "a" / "escaped").read_bytes() == b"x"
    assert not (tmp_path / "escaped").exists()
    for entry in tmp_path.rglob("*"):
        if entry.is_symlink() or entry.is_file():
            assert entry.is_relative_to(target)
            assert entry.resolve().is_relative_to(target)


def _data_filter_rejects_subdir_links(tmp_path):
    # early backports of the data filter resolve symlink targets from the
    # destination root instead of the link's folder (CPython gh-107845)
    probe = tarfile.TarInfo("sub/link")
    probe.type = tarfile.SYMTYPE
    probe.linkname = "../target"
    try:
        tarfile.data_filter(probe, str(tmp_path))
    except tarfile.FilterError:
        return True
    return False


def test_extracts_safe_members(tmp_path, extraction_mode):
    if extraction_mode == "data_filter" and _data_filter_rejects_subdir_links(tmp_path):
        pytest.skip("tarfile data filter rejects in-tree subdirectory symlinks")
    package_path = _run_extract(
        tmp_path,
        [
            ("output", "dir", None),
            ("lambda.zip", "file", None),
            ("sub", "dir", None),
            ("sub/f.py", "file", None),
            ("sub/link", "symlink", "../lambda.zip"),
        ],
    )
    assert (package_path / "lambda.zip").is_file()
    assert (package_path / "sub" / "f.py").is_file()
    assert (package_path / "sub" / "link").resolve() == (
        package_path / "lambda.zip"
    ).resolve()


def test_extracts_only_into_package_path(tmp_path, extraction_mode):
    # members of the docker /output/ archive must not touch the working directory
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "config").write_bytes(b"original")

    package_path = _run_extract(
        tmp_path,
        [
            ("output", "dir", None),
            ("output/.git", "dir", None),
            ("output/.git/config", "file", None),
        ],
    )

    assert (tmp_path / ".git" / "config").read_bytes() == b"original"
    assert (package_path / ".git" / "config").read_bytes() == b"x"
