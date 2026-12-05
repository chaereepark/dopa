"""Settings shows which remote and GitHub account the vault syncs with; tokens in a remote URL never show."""
import subprocess

from dopa import gitinfo

STATUS = """github.com
  ✓ Logged in to github.com account work-me (keyring)
  - Active account: false
  - Token: gho_****

  ✓ Logged in to github.com account octo-me (keyring)
  - Active account: true
"""


def test_parsers():
    assert gitinfo.clean_url("https://x-access-token:ghp_abc@github.com/me/vault.git") == "https://github.com/me/vault.git"
    assert gitinfo.repo_of("git@github.com:me/vault.git") == "me/vault"
    assert gitinfo.repo_of("https://github.com/me/my.vault") == "me/my.vault" and gitinfo.repo_of("https://gitlab.com/a/b") is None
    assert gitinfo.gh_login(STATUS) == "octo-me" and gitinfo.gh_login("You are not logged into any GitHub hosts") is None


def test_info_on_a_repo(tmp_path):
    g = lambda *a: subprocess.run(["git", "-C", str(tmp_path), *a], check=True, capture_output=True)  # noqa: E731
    g("init", "-q", "-b", "main")
    g("remote", "add", "origin", "https://tok@github.com/me/vault.git")
    g("config", "user.name", "Me")
    i = gitinfo.info(str(tmp_path))
    assert i["git"] and i["repo"] == "me/vault" and "tok" not in i["remote"] and i["branch"] == "main" and i["name"] == "Me"
    assert gitinfo.info(str(tmp_path / "nope"))["git"] is False
