import os

from fastapi import BackgroundTasks, FastAPI, Request

from app.messenger import dispatch_events, verify_webhook as messenger_verify_webhook
from app.telegram_bot import handle_update

app = FastAPI(title="AI Sales Assistant")


@app.get("/")
def root():
    return {"status": "ok"}


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/telegram/webhook")
async def telegram_webhook(request: Request, background_tasks: BackgroundTasks):
    secret = os.environ.get("TELEGRAM_WEBHOOK_SECRET", "")
    if secret:
        header = request.headers.get("X-Telegram-Bot-Api-Secret-Token", "")
        if header != secret:
            return {"ok": False}

    update = await request.json()
    background_tasks.add_task(handle_update, update)
    return {"ok": True}


@app.get("/messenger/webhook")
async def messenger_webhook_verify(request: Request):
    return await messenger_verify_webhook(request)


@app.post("/messenger/webhook")
async def messenger_webhook(request: Request, background_tasks: BackgroundTasks):
    # Meta requires a 200 response quickly; process events after replying.
    body = await request.json()
    background_tasks.add_task(dispatch_events, body)
    return {"ok": True}
