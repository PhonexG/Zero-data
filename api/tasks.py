import inspect
import os
import shutil
import zipfile
from pathlib import Path
from celery import shared_task
from core.main import DataGenerator


@shared_task(bind=True)
def generate_data_task(self, config_data: dict, task_id: str):
    output_dir = Path(f"/tmp/zero_data/{task_id}")
    output_dir.mkdir(parents=True, exist_ok=True)

    try:
        def on_progress(current: int, total: int):
            self.update_state(
                state="PROGRESS",
                meta={
                    "current": current,
                    "total": total,
                    "percent": int((current / total) * 100) if total > 0 else 0,
                },
            )

        generator = DataGenerator(config=config_data)

        sig = inspect.signature(generator.save)
        save_kwargs = {"output_dir": output_dir}
        if "workers" in sig.parameters:
            save_kwargs["workers"] = 1
        if "progress_callback" in sig.parameters:
            save_kwargs["progress_callback"] = on_progress

        output_files = generator.save(**save_kwargs)

        if not output_files:
            raise Exception("No files were generated")

        final_file_path = None
        if len(output_files) > 1:
            zip_path = output_dir / "export.zip"
            with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
                for file_path in output_files:
                    if os.path.exists(file_path):
                        zf.write(file_path, arcname=os.path.basename(file_path))
            final_file_path = str(zip_path)
        else:
            final_file_path = str(output_files[0])

        if not os.path.exists(final_file_path):
            raise Exception("Final file not found")

        return {"status": "completed", "file_path": final_file_path}

    except Exception as e:
        self.update_state(
            state="FAILURE",
            meta={"exc_type": type(e).__name__, "exc_message": str(e)},
        )
        raise e


@shared_task
def cleanup_old_tasks(days: int = 7):
    from datetime import datetime, timedelta

    tmp_dir = Path("/tmp/zero_data")
    if not tmp_dir.exists():
        return {"deleted": 0}

    cutoff_time = datetime.now() - timedelta(days=days)
    deleted_count = 0

    for task_dir in tmp_dir.iterdir():
        if task_dir.is_dir():
            dir_mtime = datetime.fromtimestamp(os.path.getmtime(task_dir))
            if dir_mtime < cutoff_time:
                try:
                    shutil.rmtree(task_dir)
                    deleted_count += 1
                except Exception:
                    pass

    return {"deleted": deleted_count}
