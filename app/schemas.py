from datetime import date, datetime

from pydantic import BaseModel, Field


class RegisterIn(BaseModel):
    username: str = Field(min_length=2, max_length=64)
    password: str = Field(min_length=6, max_length=128)


class LoginIn(BaseModel):
    username: str
    password: str


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    username: str
    role: str = "user"


class MeOut(BaseModel):
    id: int
    username: str
    role: str = "user"
    is_active: bool = True
    created_at: datetime | None = None


class ChangePasswordIn(BaseModel):
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=6, max_length=128)


class ChangeUsernameIn(BaseModel):
    new_username: str = Field(min_length=2, max_length=64)
    password: str = Field(min_length=1, max_length=128)


class AdminCreateUserIn(BaseModel):
    username: str = Field(min_length=2, max_length=64)
    password: str = Field(min_length=6, max_length=128)
    role: str = Field(default="user", pattern="^(admin|user)$")


class AdminUpdateUserIn(BaseModel):
    role: str | None = Field(default=None, pattern="^(admin|user)$")
    is_active: bool | None = None
    password: str | None = Field(default=None, min_length=6, max_length=128)


class UserOut(BaseModel):
    id: int
    username: str
    role: str
    is_active: bool
    created_at: datetime | None = None


class AttachmentOut(BaseModel):
    id: int
    original_name: str
    content_type: str
    size: int
    url: str
    created_at: datetime
    is_image: bool = False


class EntryOut(BaseModel):
    id: int
    entry_date: date
    title: str | None
    content_md: str
    is_starred: bool
    moods: list[str] = []
    tags: list[str] = []
    created_at: datetime
    updated_at: datetime
    deleted_at: datetime | None = None
    has_content: bool = True
    attachments: list[AttachmentOut] = []


class EntryListItem(BaseModel):
    id: int
    entry_date: date
    title: str | None
    is_starred: bool
    moods: list[str] = []
    tags: list[str] = []
    updated_at: datetime
    preview: str
    deleted_at: datetime | None = None
    snippet: str | None = None
    has_content: bool = False
    label: str = "未命名"


class DayEntryItem(BaseModel):
    id: int
    entry_date: date
    title: str | None
    preview: str
    is_starred: bool
    moods: list[str] = []
    tags: list[str] = []
    updated_at: datetime
    has_content: bool = False
    label: str


class EntryUpsertIn(BaseModel):
    title: str | None = None
    content_md: str = ""
    is_starred: bool | None = None
    moods: str | list[str] | None = None
    # legacy single-mood field still accepted
    mood: str | list[str] | None = None
    tags: str | list[str] | None = None
    entry_date: date | None = None
    # Autosave should write body without creating a history snapshot.
    create_revision: bool = True


class StarIn(BaseModel):
    is_starred: bool


class CalendarOut(BaseModel):
    year: int
    month: int
    days: list[dict]


class YearCalendarOut(BaseModel):
    year: int
    days: list[dict]


class YearCount(BaseModel):
    year: int
    count: int
    starred: int = 0


class DiaryStatsOut(BaseModel):
    earliest_year: int | None = None
    latest_year: int | None = None
    total: int = 0
    starred: int = 0
    by_year: list[YearCount] = []


class RevisionOut(BaseModel):
    id: int
    version: int
    title: str | None
    content_md: str
    created_at: datetime


class StatusOut(BaseModel):
    allow_register: bool
    has_users: bool
    app_name: str


class ImportResult(BaseModel):
    imported: int
    skipped: int
    errors: list[str] = []


class TagStat(BaseModel):
    tag: str
    count: int


class MetaOptionsOut(BaseModel):
    moods: list[dict]
    tags: list[TagStat]
