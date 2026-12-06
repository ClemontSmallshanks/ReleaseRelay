from datetime import datetime
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints, model_validator

from .models import Platform, Status
from .security import telegram_chat, telegram_token, webhook_url
from .services.templates import DEFAULT_COLOUR, validate_template

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
Template = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000), AfterValidator(validate_template)]
Webhook = Annotated[str, StringConstraints(max_length=500), AfterValidator(webhook_url)]
BotToken = Annotated[str, StringConstraints(max_length=160), AfterValidator(telegram_token)]
ChatId = Annotated[str, StringConstraints(max_length=40), AfterValidator(telegram_chat)]
Colour = Annotated[int, Field(ge=0, le=0xFFFFFF)]
Ids = Annotated[list[Annotated[int, Field(gt=0)]], Field(max_length=100)]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Patch(Input):
    @model_validator(mode="after")
    def reject_null(self):
        if any(getattr(self, key) is None for key in self.model_fields_set):
            raise ValueError("Omit fields that should remain unchanged.")
        return self


class ChannelCreate(Input):
    source: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
    enabled: bool = True
    destination_ids: Ids = Field(default_factory=list)


class ChannelPatch(Patch):
    enabled: bool | None = None
    destination_ids: Ids | None = None


class DestinationFields(Input):
    announcement_template: Template | None = None
    embed_colour: Colour = DEFAULT_COLOUR
    include_thumbnail: bool = True


class DestinationCreate(DestinationFields):
    platform: Platform = Platform.DISCORD
    name: Name
    webhook_url: Webhook | None = Field(default=None, repr=False, json_schema_extra={"writeOnly": True})
    telegram_bot_token: BotToken | None = Field(default=None, repr=False, json_schema_extra={"writeOnly": True})
    telegram_chat_id: ChatId | None = Field(default=None, description="Numeric chat ID as text, or a public @username.")
    silent_notifications: bool = False
    enabled: bool = True
    channel_ids: Ids = Field(default_factory=list)

    @model_validator(mode="after")
    def check_credentials(self):
        if self.platform == Platform.DISCORD:
            if not self.webhook_url or self.telegram_bot_token or self.telegram_chat_id:
                raise ValueError("A Discord destination requires a webhook URL.")
        elif self.webhook_url or not self.telegram_bot_token or not self.telegram_chat_id:
            raise ValueError("A Telegram destination requires a bot token and chat ID or @username.")
        return self


class DestinationPatch(Patch):
    name: Name | None = None
    webhook_url: Webhook | None = Field(default=None, repr=False, json_schema_extra={"writeOnly": True})
    telegram_bot_token: BotToken | None = Field(default=None, repr=False, json_schema_extra={"writeOnly": True})
    telegram_chat_id: ChatId | None = Field(default=None, description="Numeric chat ID as text, or a public @username.")
    include_thumbnail: bool | None = None
    silent_notifications: bool | None = None
    announcement_template: Template | None = None
    embed_colour: Colour | None = None
    enabled: bool | None = None
    channel_ids: Ids | None = None


class Preview(DestinationFields):
    platform: Platform = Platform.DISCORD
    video_id: Annotated[int, Field(gt=0)] | None = None


class SettingsPatch(Patch):
    poll_interval: Annotated[int, Field(ge=30, le=86400)] | None = None
    automatic: bool | None = None
    retry_limit: Annotated[int, Field(ge=0, le=5)] | None = None
    demo_mode: bool | None = None


class SettingsOut(BaseModel):
    poll_interval: int
    automatic: bool
    retry_limit: int
    demo_mode: bool
    version: str
    python: str
    database: str


class View(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class ChannelOut(View):
    id: int
    youtube_channel_id: str
    channel_name: str
    channel_url: str
    enabled: bool
    initialized: bool
    created_at: datetime
    archived_at: datetime | None
    last_checked_at: datetime | None
    last_successful_check: datetime | None
    last_error: str | None
    destination_ids: list[int]
    demo: bool


class DestinationOut(View):
    id: int
    platform: Platform
    telegram_chat_id: str | None
    telegram_bot_username: str | None
    telegram_bot_name: str | None
    telegram_chat_name: str | None
    telegram_chat_type: str | None
    include_thumbnail: bool
    silent_notifications: bool
    verified_at: datetime | None
    delivered: int
    failed: int
    name: str
    webhook_mask: str
    announcement_template: str
    embed_colour: int
    enabled: bool
    created_at: datetime
    updated_at: datetime
    archived_at: datetime | None
    blocked_reason: str | None
    channel_ids: list[int]
    demo: bool


class VideoOut(View):
    id: int
    youtube_video_id: str
    channel_id: int
    title: str
    description: str
    url: str
    thumbnail_url: str | None
    published_at: datetime
    discovered_at: datetime
    is_baseline: bool
    demo: bool


class DeliveryOut(View):
    id: int
    video: VideoOut
    destination_id: int
    destination_name: str
    platform: Platform
    external_message_id: str | None
    channel_name: str
    status: Status
    attempts: int
    last_attempt_at: datetime | None
    next_retry_at: datetime | None
    delivered_at: datetime | None
    discord_message_id: str | None
    error_message: str | None
    can_retry: bool
    created_at: datetime
    demo: bool


class HistoryOut(BaseModel):
    items: list[DeliveryOut]
    total: int


class SchedulerOut(BaseModel):
    automatic: bool
    demo_mode: bool
    running: bool
    next_check_at: datetime | None


class CheckOut(BaseModel):
    checked: int
    discovered: int
    queued: int
    errors: int


class DashboardOut(BaseModel):
    channels: int
    destinations: int
    discord_destinations: int
    telegram_destinations: int
    delivered: int
    failed: int
    pending: int
    scheduler: SchedulerOut
    last_successful_check: datetime | None
    recent_announcements: list[DeliveryOut]
    recent_errors: list[DeliveryOut]
    channel_errors: list[ChannelOut]


class PreviewEmbed(BaseModel):
    title: str
    url: str
    description: str | None = None
    author: dict[str, str]
    timestamp: datetime
    color: int
    image: dict[str, str] | None = None


class PreviewOut(BaseModel):
    platform: Literal["discord"] = "discord"
    content: str
    embeds: list[PreviewEmbed]
    allowed_mentions: dict


class TelegramPreview(BaseModel):
    platform: Literal["telegram"] = "telegram"
    heading: str
    title: str
    channel: str
    timestamp: str
    body: str
    thumbnail: str | None
    url: str
    bot_name: str


class TestOut(BaseModel):
    message: str
    discord_message_id: str | None = None
    external_message_id: str | None = None
    telegram_bot_username: str | None = None
    telegram_bot_name: str | None = None
    telegram_chat_name: str | None = None
    telegram_chat_type: str | None = None


class Retry(Input):
    acknowledge_uncertain: bool = False


class Simulation(Input):
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=180)] = "The Last Signal — Official Short Film"
    outcome: Literal["delivered", "retry", "failed"] = "delivered"
    repeat_last: bool = False
    failure_platform: Platform = Platform.DISCORD


class SimulationOut(BaseModel):
    video: VideoOut
    discovered: int
    queued: int


class HealthOut(BaseModel):
    status: Literal["ok"]
