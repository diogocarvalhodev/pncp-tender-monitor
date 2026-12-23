from fastapi import FastAPI

app = FastAPI(title="PNCP Tender Monitor")


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
