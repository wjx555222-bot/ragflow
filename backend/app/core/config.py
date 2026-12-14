from pydantic_settings import BaseSettings
from pydantic import field_validator, Field


class Settings(BaseSettings):
    model_connection_encryption_key: str = ""
    model_connection_allowed_origins: str = ""
    model_timeout_seconds: float = Field(default=30, gt=0, le=120)
    database_url: str = "sqlite+aiosqlite:///./ragflow.db"
    secret_key: str = ""

    deepseek_api_key: str = ""
    deepseek_base_url: str = "https://api.deepseek.com/v1"
    deepseek_model: str = "deepseek-flash"

    pdf_ocr_enabled: bool = True
    pdf_ocr_max_pages: int = Field(default=10, ge=1, le=20)
    pdf_ocr_timeout_seconds: int = Field(default=45, ge=1, le=90)
    embedding_model: str = "BAAI/bge-small-zh-v1.5"
    embedding_device: str = "cpu"
    embedding_dim: int = 512

    chroma_persist_dir: str = "./chroma_data"
    chunk_size: int = 500
    chunk_overlap: int = 50
    retrieval_top_k: int = 5
    retrieval_min_similarity: float = Field(default=0.5, ge=-1, le=1)

    upload_dir: str = "./uploads"
    max_upload_size_mb: int = 20

    @field_validator("model_connection_encryption_key")
    @classmethod
    def connection_encryption_key(cls, value: str) -> str:
        if value and len(value) < 32:
            raise ValueError("MODEL_CONNECTION_ENCRYPTION_KEY must have at least 32 characters")
        return value

    @field_validator("secret_key")
    @classmethod
    def strong_secret(cls, value: str) -> str:
        if len(value) < 32 or any(word in value.lower() for word in ("change-me", "change-in-production", "your-secret")):
            raise ValueError("Set SECRET_KEY to a unique random secret of at least 32 characters before starting")
        return value

    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"


settings = Settings()
