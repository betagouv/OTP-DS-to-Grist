from sqlalchemy import (
    Integer,
    String,
    Text,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    UniqueConstraint,
    false,
    text,
    true,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, DeclarativeBase
from datetime import datetime, timezone
from typing import Any


# Les modèles décrivent la base telle qu'elle existe : colonnes TEXT, valeurs
# par défaut côté base (server_default) en plus de celles appliquées par l'ORM.
# tests/python/db/test_models.py vérifie qu'Alembic n'y détecte aucun écart.


class Base(DeclarativeBase):
    pass


class OtpConfiguration(Base):
    __tablename__: str = "otp_configurations"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ds_api_token: Mapped[str | None] = mapped_column(Text)
    demarche_number: Mapped[str | None] = mapped_column(Text)
    grist_base_url: Mapped[str | None] = mapped_column(Text)
    grist_api_key: Mapped[str | None] = mapped_column(Text)
    grist_doc_id: Mapped[str | None] = mapped_column(Text)
    grist_user_id: Mapped[str | None] = mapped_column(Text, server_default="")
    grist_user_email: Mapped[str | None] = mapped_column(Text)
    # Filter columns
    filter_date_start: Mapped[str | None] = mapped_column(Text)
    filter_date_end: Mapped[str | None] = mapped_column(Text)
    filter_statuses: Mapped[str | None] = mapped_column(Text)
    filter_groups: Mapped[str | None] = mapped_column(Text)


class UserSchedule(Base):
    __tablename__: str = "user_schedules"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    otp_config_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("otp_configurations.id", ondelete="SET NULL")
    )
    frequency: Mapped[str | None] = mapped_column(
        Text, default="daily", server_default="daily"
    )
    enabled: Mapped[bool | None] = mapped_column(
        Boolean, default=False, server_default=false()
    )


class SyncLog(Base):
    __tablename__: str = "sync_logs"
    __table_args__ = (
        Index("ix_sync_logs_otp_config_id_timestamp", "otp_config_id", "timestamp"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    grist_user_id: Mapped[str | None] = mapped_column(Text)
    grist_doc_id: Mapped[str | None] = mapped_column(Text)
    otp_config_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("otp_configurations.id", ondelete="SET NULL")
    )
    demarche_number: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str | None] = mapped_column(Text)
    message: Mapped[str | None] = mapped_column(Text)
    timestamp: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        server_default=text("CURRENT_TIMESTAMP"),
    )
    auto: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default=true(), nullable=False
    )
    success_count: Mapped[int | None] = mapped_column(Integer)
    error_count: Mapped[int | None] = mapped_column(Integer)
    # Métadonnées de la synchronisation (ticket 567) : NULL sur les lignes
    # historiques et sur les échecs survenus avant leur calcul
    duration_seconds: Mapped[float | None] = mapped_column(Float)
    force_full_sync: Mapped[bool | None] = mapped_column(Boolean)
    filters_hash: Mapped[str | None] = mapped_column(Text)
    # Erreurs d'une synchro en échec ; NULL si elle a réussi. Première erreur de
    # chaque dossier en échec (au plus utils.log.MAX_SYNC_ERRORS, dans l'ordre),
    # leur nombre total, et erreurs sans lien avec un dossier :
    # {"dossiers": [{"dossier", "timestamp", "message"}], "dossiers_total",
    #  "general": [{"timestamp", "message"}]}
    errors: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    # Dates depuis lesquelles la synchronisation suivante demandera à DN les
    # dossiers modifiés et supprimés (ticket 621, voir sync/incremental.py).
    # NULL si la synchro n'en a pas laissé (sous-processus en échec, lignes
    # historiques) : la suivante repart de la dernière ligne qui en a.
    modified_dossiers_since: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    deleted_dossiers_since: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )


class IpBlocklist(Base):
    __tablename__: str = "ip_blocklist"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ip: Mapped[str] = mapped_column(String(45), unique=True)
    ban_count: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )
    banned_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class OtpConfigIp(Base):
    """Dernier passage de chaque IP sur chaque configuration (exploitation)."""

    __tablename__: str = "otp_config_ips"
    # La contrainte d'unicité sert aussi d'index pour la recherche par IP
    __table_args__ = (
        UniqueConstraint("ip", "otp_config_id", name="uq_otp_config_ips_ip_config"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ip: Mapped[str] = mapped_column(String(45))
    otp_config_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("otp_configurations.id", ondelete="CASCADE"),
        index=True,
    )
    seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class DnWebhookDelivery(Base):
    """
    Notification webhook reçue de DN, gardée brute quelques jours pour les tests
    de réception (voir dn/webhook_deliveries.py).
    """

    __tablename__: str = "dn_webhook_deliveries"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        server_default=text("CURRENT_TIMESTAMP"),
        index=True,
    )
    # En-têtes Standard Webhooks, tels que reçus
    delivery_id: Mapped[str] = mapped_column(Text)
    timestamp: Mapped[str] = mapped_column(Text)
    signature: Mapped[str] = mapped_column(Text)
    body: Mapped[str] = mapped_column(Text)
