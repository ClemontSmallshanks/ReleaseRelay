from datetime import datetime
from enum import StrEnum

from sqlalchemy import CheckConstraint, Column, Enum, ForeignKey, Index, Table, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .database import Base, UTCDateTime, now


class Platform(StrEnum):
    DISCORD = "discord"
    TELEGRAM = "telegram"


class Status(StrEnum):
    PENDING = "pending"
    PROCESSING = "processing"
    DELIVERED = "delivered"
    RETRYING = "retrying"
    FAILED = "failed"
    UNCERTAIN = "uncertain"


channel_destinations = Table(
    "channel_destinations", Base.metadata,
    Column("channel_id", ForeignKey("channels.id", ondelete="CASCADE"), primary_key=True),
    Column("destination_id", ForeignKey("destinations.id", ondelete="CASCADE"), primary_key=True, index=True),
    Column("eligible_since", UTCDateTime(), nullable=False, default=lambda: now().replace(microsecond=0)),
)


class Channel(Base):
    __tablename__ = "channels"

    id: Mapped[int] = mapped_column(primary_key=True)
    youtube_channel_id: Mapped[str] = mapped_column(unique=True)
    channel_name: Mapped[str]
    channel_url: Mapped[str]
    enabled: Mapped[bool] = mapped_column(default=True)
    initialized: Mapped[bool] = mapped_column(default=False)
    created_at: Mapped[datetime] = mapped_column(default=now)
    archived_at: Mapped[datetime | None]
    baseline_at: Mapped[datetime]
    last_checked_at: Mapped[datetime | None]
    last_successful_check: Mapped[datetime | None]
    last_error: Mapped[str | None]
    destinations: Mapped[list["Destination"]] = relationship(secondary=channel_destinations, back_populates="channels")
    videos: Mapped[list["Video"]] = relationship(back_populates="channel", passive_deletes="all")


class Destination(Base):
    __tablename__ = "destinations"
    __table_args__ = (CheckConstraint("embed_colour BETWEEN 0 AND 16777215"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str]
    platform: Mapped[str] = mapped_column(default=Platform.DISCORD, server_default="discord")
    encrypted_bot_token: Mapped[str | None]
    telegram_fingerprint: Mapped[str | None] = mapped_column(unique=True, index=True)
    telegram_bot_key: Mapped[str | None]
    telegram_chat_id: Mapped[str | None]
    telegram_resolved_chat_id: Mapped[str | None]
    telegram_bot_username: Mapped[str | None]
    telegram_bot_name: Mapped[str | None]
    telegram_chat_name: Mapped[str | None]
    telegram_chat_type: Mapped[str | None]
    include_thumbnail: Mapped[bool] = mapped_column(default=True, server_default="1")
    silent_notifications: Mapped[bool] = mapped_column(default=False, server_default="0")
    verified_at: Mapped[datetime | None]
    encrypted_webhook_url: Mapped[str | None]
    webhook_fingerprint: Mapped[str | None] = mapped_column(unique=True)
    announcement_template: Mapped[str]
    embed_colour: Mapped[int]
    enabled: Mapped[bool] = mapped_column(default=True)
    created_at: Mapped[datetime] = mapped_column(default=now)
    updated_at: Mapped[datetime] = mapped_column(default=now, onupdate=now)
    archived_at: Mapped[datetime | None]
    cooldown_until: Mapped[datetime | None]
    blocked_reason: Mapped[str | None]
    channels: Mapped[list[Channel]] = relationship(secondary=channel_destinations, back_populates="destinations")
    deliveries: Mapped[list["Delivery"]] = relationship(back_populates="destination", passive_deletes="all")


class Video(Base):
    __tablename__ = "videos"

    id: Mapped[int] = mapped_column(primary_key=True)
    youtube_video_id: Mapped[str] = mapped_column(unique=True)
    channel_id: Mapped[int] = mapped_column(ForeignKey("channels.id", ondelete="CASCADE"), index=True)
    title: Mapped[str]
    description: Mapped[str]
    url: Mapped[str]
    thumbnail_url: Mapped[str | None]
    published_at: Mapped[datetime] = mapped_column(index=True)
    discovered_at: Mapped[datetime] = mapped_column(default=now)
    is_baseline: Mapped[bool]
    demo_outcome: Mapped[str | None]
    demo_platform: Mapped[str | None]
    channel: Mapped[Channel] = relationship(back_populates="videos")
    deliveries: Mapped[list["Delivery"]] = relationship(back_populates="video", passive_deletes="all")


class Delivery(Base):
    __tablename__ = "deliveries"
    __table_args__ = (
        UniqueConstraint("video_id", "destination_id"),
        Index("ix_delivery_due", "status", "next_retry_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    video_id: Mapped[int] = mapped_column(ForeignKey("videos.id", ondelete="CASCADE"))
    destination_id: Mapped[int] = mapped_column(ForeignKey("destinations.id", ondelete="CASCADE"), index=True)
    status: Mapped[Status] = mapped_column(
        Enum(Status, native_enum=False, create_constraint=True, values_callable=lambda values: [v.value for v in values]),
        default=Status.PENDING,
    )
    attempts: Mapped[int] = mapped_column(default=0)
    retry_count: Mapped[int] = mapped_column(default=0)
    last_attempt_at: Mapped[datetime | None]
    next_retry_at: Mapped[datetime | None]
    delivered_at: Mapped[datetime | None]
    discord_message_id: Mapped[str | None]
    external_message_id: Mapped[str | None]
    error_message: Mapped[str | None]
    created_at: Mapped[datetime] = mapped_column(default=now, index=True)
    video: Mapped[Video] = relationship(back_populates="deliveries")
    destination: Mapped[Destination] = relationship(back_populates="deliveries")


class Setting(Base):
    __tablename__ = "settings"

    key: Mapped[str] = mapped_column(primary_key=True)
    value: Mapped[str]
