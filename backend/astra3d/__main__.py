import uvicorn

from .config import load_settings


def main() -> None:
    settings = load_settings()
    uvicorn.run(
        "astra3d.api.app:app",
        host=settings.host,
        port=settings.port,
        log_level="info",
        reload=False,
        access_log=False,
    )


if __name__ == "__main__":
    main()
