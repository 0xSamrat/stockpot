"""HTTP routers."""

from app.api.demo import router as demo_router
from app.api.exchange import router as exchange_router
from app.api.fulfilment import router as fulfilment_router
from app.api.judge import router as judge_router
from app.api.kitchens import router as kitchens_router
from app.api.linq_webhooks import router as linq_webhooks_router
from app.api.onboarding import router as onboarding_router
from app.api.payouts import admin_router as payouts_admin_router
from app.api.payouts import router as payouts_router
from app.api.provenance import router as provenance_router
from app.api.stock import router as stock_router
from app.api.web import router as web_router
from app.api.webhooks import router as webhooks_router

__all__ = [
    "demo_router",
    "exchange_router",
    "fulfilment_router",
    "judge_router",
    "kitchens_router",
    "onboarding_router",
    "payouts_admin_router",
    "payouts_router",
    "linq_webhooks_router",
    "provenance_router",
    "stock_router",
    "web_router",
    "webhooks_router",
]
