"""Reserve each model call before network I/O. Count failed attempts and retries."""
from datetime import date

from langchain_core.callbacks.usage import UsageMetadataCallbackHandler
from sqlalchemy.dialects.mysql import insert

from ..config import get_settings
from ..database import SessionLocal
from ..models import ModelUsage


class BudgetExceeded(RuntimeError):
    pass


def reserve(day, settings):
    with SessionLocal.begin() as db:
        db.execute(insert(ModelUsage).values(day=day, calls=0, cost=0).on_duplicate_key_update(day=day))
        row = db.get(ModelUsage, day, with_for_update=True)
        if row.calls >= settings.model_daily_calls or (
                settings.model_daily_budget and row.cost >= settings.model_daily_budget):
            raise BudgetExceeded("今日模型额度已用完，请次日重试或联系平台管理员")
        row.calls += 1


def invoke(model, messages, config):
    settings = get_settings()
    day = date.today().isoformat()
    reserve(day, settings)
    if not (settings.input_price_per_million or settings.output_price_per_million):
        return model.invoke(messages, config=config)
    tracker = UsageMetadataCallbackHandler()
    options = dict(config or {})
    options["callbacks"] = [*options.get("callbacks", []), tracker]
    try:
        return model.invoke(messages, config=options)
    finally:
        cost = sum(t.get("input_tokens", 0) * settings.input_price_per_million +
                   t.get("output_tokens", 0) * settings.output_price_per_million
                   for t in tracker.usage_metadata.values()) / 1e6
        if cost:
            with SessionLocal.begin() as db:
                db.query(ModelUsage).filter_by(day=day).update({"cost": ModelUsage.cost + cost})
