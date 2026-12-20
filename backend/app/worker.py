"""Celery worker + Beat harmonogram (časové pásmo Europe/Bratislava).

RÁNO 06:00      zápasy, výsledky, kurzy, zranenia, vyhodnotenie, predbežné predikcie
POČAS DŇA       každé 2 h (8–22): zranenia, správy, kurzy, aktualizácia pravdepodobností
PRED ZÁPASOM    každých 10 min: zápasy do 75 min → zostavy, kurzy, FINÁLNA zamknutá predikcia
KURZY           každých 30 min: sledovanie pohybu kurzov (CLV)
PO ZÁPASE       každú hodinu: výsledky + vyhodnotenie tipov, CLV, pamäť agenta
UČENIE          nedeľa 03:00: tréning, walk-forward test, champion–challenger
"""
from celery import Celery
from celery.schedules import crontab

from app.config import get_settings

settings = get_settings()
celery_app = Celery("afba", broker=settings.redis_url, backend=settings.redis_url)
celery_app.conf.timezone = settings.timezone
celery_app.conf.broker_connection_retry_on_startup = True


@celery_app.task(name="run_job")
def run_job(name: str, **kwargs):
    from app.services.jobs import JOBS

    return JOBS[name](**kwargs)


celery_app.conf.beat_schedule = {
    "morning": {"task": "run_job", "schedule": crontab(hour=6, minute=0), "args": ["morning"]},
    "daytime": {"task": "run_job", "schedule": crontab(hour="8-22/2", minute=15), "args": ["daytime_update"]},
    "final": {"task": "run_job", "schedule": crontab(minute="*/10"), "args": ["final_predictions"]},
    "odds": {"task": "run_job", "schedule": crontab(minute="*/30"), "args": ["refresh_odds"], "kwargs": {"hours": 6}},
    "results": {"task": "run_job", "schedule": crontab(minute=40), "args": ["refresh_fixtures"], "kwargs": {"days": 2}},
    "settle": {"task": "run_job", "schedule": crontab(minute=50), "args": ["settle"]},
    "train": {"task": "run_job", "schedule": crontab(hour=3, minute=0, day_of_week="sun"), "args": ["train"]},
}
