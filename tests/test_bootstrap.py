from unittest.mock import patch

import pytest

from app.cli.bootstrap_super_admin import main


def test_bootstrap_rejects_duplicate_super_admin() -> None:
    with patch("app.cli.bootstrap_super_admin.AuthRepository") as repo_cls:
        repo_cls.return_value.count_super_admins.return_value = 1
        with patch("app.cli.bootstrap_super_admin.create_engine"):
            assert main() == 2
