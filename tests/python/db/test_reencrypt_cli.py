import re
import subprocess
from pathlib import Path

import pytest
from cryptography.fernet import Fernet, InvalidToken

from database.models import OtpConfiguration
from tools import reencrypt_cli

OLD_KEY = Fernet.generate_key().decode()
NEW_KEY = Fernet.generate_key().decode()

TOKEN_DS = "token-ds-secret"
CLE_GRIST = "grist-key-secret"


@pytest.fixture
def encrypted_config(db_session) -> OtpConfiguration:
    """Une configuration dont les secrets sont chiffrés avec l'ancienne clé."""
    fernet_old = Fernet(OLD_KEY.encode())
    config = OtpConfiguration(
        grist_user_id="userA",
        grist_doc_id="docA",
        ds_api_token=fernet_old.encrypt(TOKEN_DS.encode()).decode(),
        grist_api_key=fernet_old.encrypt(CLE_GRIST.encode()).decode(),
    )
    db_session.add(config)
    db_session.commit()

    return config


class TestReencryptAll:
    def test_dry_run_ne_change_rien(self, db_session, encrypted_config):
        avant = (encrypted_config.ds_api_token, encrypted_config.grist_api_key)

        readable, unreadable = reencrypt_cli.reencrypt_all(
            db_session, OLD_KEY, NEW_KEY, dry_run=True
        )

        assert (readable, unreadable) == (2, 0)
        db_session.refresh(encrypted_config)
        assert (encrypted_config.ds_api_token, encrypted_config.grist_api_key) == avant

    def test_applique_rechiffre_avec_la_nouvelle_cle(self, db_session, encrypted_config):
        readable, unreadable = reencrypt_cli.reencrypt_all(
            db_session, OLD_KEY, NEW_KEY, dry_run=False
        )

        assert (readable, unreadable) == (2, 0)
        db_session.refresh(encrypted_config)
        fernet_new = Fernet(NEW_KEY.encode())
        assert fernet_new.decrypt(encrypted_config.ds_api_token.encode()).decode() == TOKEN_DS
        assert fernet_new.decrypt(encrypted_config.grist_api_key.encode()).decode() == CLE_GRIST
        with pytest.raises(InvalidToken):
            Fernet(OLD_KEY.encode()).decrypt(encrypted_config.ds_api_token.encode())

    def test_valeur_illisible_comptee_sans_bloquer(self, db_session, encrypted_config):
        encrypted_config.ds_api_token = "pas-un-jeton-fernet"
        db_session.commit()

        readable, unreadable = reencrypt_cli.reencrypt_all(
            db_session, OLD_KEY, NEW_KEY, dry_run=False
        )

        assert (readable, unreadable) == (1, 1)


class TestVerifyAll:
    def test_compte_selon_la_cle(self, db_session, encrypted_config):
        assert reencrypt_cli.verify_all(db_session, NEW_KEY) == (0, 2)
        reencrypt_cli.reencrypt_all(db_session, OLD_KEY, NEW_KEY, dry_run=False)
        assert reencrypt_cli.verify_all(db_session, NEW_KEY) == (2, 0)


class TestBackupNeeded:
    def test_uniquement_en_mode_ecriture(self):
        assert reencrypt_cli.backup_needed(dry_run=False, verify_new=False)
        assert not reencrypt_cli.backup_needed(dry_run=True, verify_new=False)
        assert not reencrypt_cli.backup_needed(dry_run=False, verify_new=True)


class TestBackupDatabase:
    URL = "postgresql://user:secret@host:5432/db"

    def test_nom_dated_a_la_racine_mot_de_passe_hors_argv(self, monkeypatch, tmp_path):
        monkeypatch.chdir(tmp_path)
        calls = []

        def fake_run(cmd, **kwargs):
            calls.append((cmd, kwargs))
            Path(cmd[cmd.index("-f") + 1]).touch()
            return subprocess.CompletedProcess(cmd, 0)

        monkeypatch.setattr(subprocess, "run", fake_run)

        target = reencrypt_cli.backup_database(self.URL, "mon-app")

        assert target.parent == tmp_path
        assert re.fullmatch(r"backup_mon-app_\d{8}-\d{6}\.dump", target.name)
        cmd, kwargs = calls[0]
        assert cmd[:3] == ["pg_dump", "-Fc", "-f"]
        assert "secret" not in cmd[-1]
        assert kwargs["env"]["PGPASSWORD"] == "secret"

    def test_echec_pg_dump_propage(self, monkeypatch, tmp_path):
        monkeypatch.chdir(tmp_path)

        def fake_run(cmd, **kwargs):
            raise subprocess.CalledProcessError(1, cmd, stderr="boom")

        monkeypatch.setattr(subprocess, "run", fake_run)

        with pytest.raises(subprocess.CalledProcessError):
            reencrypt_cli.backup_database(self.URL, "mon-app")


class TestMain:
    def test_sans_cles_environnement_ca_renvoie_une_erreur(self, monkeypatch, capsys):
        monkeypatch.delenv("ENCRYPTION_KEY_OLD", raising=False)
        monkeypatch.delenv("ENCRYPTION_KEY_NEW", raising=False)

        assert reencrypt_cli.main(["--app", "test"]) == 1

        assert "ENCRYPTION_KEY_OLD" in capsys.readouterr().err

    def test_cles_identiques_refusees(self, monkeypatch):
        monkeypatch.setenv("ENCRYPTION_KEY_OLD", OLD_KEY)
        monkeypatch.setenv("ENCRYPTION_KEY_NEW", OLD_KEY)

        assert reencrypt_cli.main(["--app", "test"]) == 1
