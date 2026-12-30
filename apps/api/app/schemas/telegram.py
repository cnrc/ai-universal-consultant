from pydantic import BaseModel, ConfigDict, Field


class TelegramUser(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: int = Field(ge=1, le=2**62)
    is_bot: bool = False
    first_name: str = Field(max_length=256)
    last_name: str | None = Field(default=None, max_length=256)
    username: str | None = Field(default=None, max_length=128)


class TelegramChat(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: int = Field(ge=-(2**62), le=2**62)
    type: str = Field(default="private", max_length=32)
    first_name: str | None = Field(default=None, max_length=256)
    last_name: str | None = Field(default=None, max_length=256)
    username: str | None = Field(default=None, max_length=128)


class TelegramMessage(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    message_id: int = Field(ge=1, le=2**62)
    from_field: TelegramUser | None = Field(None, alias="from")
    chat: TelegramChat
    date: int = Field(ge=0, le=2**62)
    text: str | None = Field(default=None, max_length=4096)


class TelegramCallbackMessage(BaseModel):
    model_config = ConfigDict(extra="ignore")

    message_id: int = Field(ge=1, le=2**63 - 1)
    chat: TelegramChat


class TelegramCallbackQuery(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    id: str = Field(min_length=1, max_length=128)
    from_field: TelegramUser | None = Field(None, alias="from")
    message: TelegramCallbackMessage | None = None
    data: str | None = Field(default=None, max_length=64)


class TelegramUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")

    # PostgreSQL INTEGER; Telegram update_id положительный 32-битный.
    update_id: int = Field(ge=0, le=2**31 - 1)
    message: TelegramMessage | None = None
    callback_query: TelegramCallbackQuery | None = None


class TelegramWebhookResponse(BaseModel):
    status: str = "ok"
