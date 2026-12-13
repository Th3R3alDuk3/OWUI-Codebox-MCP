from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        # An empty value counts as unset.
        env_ignore_empty=True,
    )

    jwt_issuer: str
    jwt_jwks_uri: str

    owui_base_url: str

    max_concurrent_sandboxes: int

    # requests per second per user; unset for no limit
    rate_limit_rps: float | None = None
    # unset for twice rate_limit_rps
    rate_limit_burst: int | None = None

    sandbox_image: str
    sandbox_index_url: str
    # true if the index uses an own certificate
    sandbox_index_insecure: bool
    # IP:port for http and https traffic; empty for none
    sandbox_proxy: str = ""
    # MiB
    sandbox_memory: int
    sandbox_cpus: int
    # seconds; per call
    sandbox_exec_timeout: float
    # seconds; how long a session waits for the next call
    sandbox_idle_timeout: float
    # seconds; at capacity, a session idle this long gives way
    sandbox_min_idle: float
    # seconds; lifetime of each microVM
    sandbox_max_duration: int
    # bytes; per file, and for what a run prints
    sandbox_max_file_size: int
    # characters returned per stream
    sandbox_max_output: int
    # per call, for input_files and output_files each
    sandbox_max_files: int


settings = Settings()  # pyright: ignore[reportCallIssue]
