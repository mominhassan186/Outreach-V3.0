"""Dedicated scheduler process. Run with: python -m app.worker"""
from apscheduler.schedulers.blocking import BlockingScheduler
from app.main import process_due_messages

scheduler = BlockingScheduler(timezone="UTC")
scheduler.add_job(process_due_messages, "interval", seconds=45, id="outreach-send-worker", max_instances=1, coalesce=True)

if __name__ == "__main__":
    print("Outreach Desk scheduler running. Press Ctrl+C to stop.")
    scheduler.start()
