import os
from pathlib import Path
from celery import shared_task
from core.main import DataGenerator

@shared_task(bind=True)
def generate_data_task(self, config_data: dict, task_id: str):
    output_dir = Path(f"/tmp/zero_data/{task_id}")
    output_dir.mkdir(parents=True, exist_ok=True)

    try:
        generator = DataGenerator(config=config_data)
        output_files = generator.save(output_dir=output_dir)

        if not output_files or not os.path.exists(output_files[0]):
            raise Exception("Generated file not found")

        return {"status": "completed", "file_path": str(output_files[0])}

    except Exception as e:
        self.update_state(
            state='FAILURE',
            meta={'exc_type': type(e).__name__, 'exc_message': str(e)}
        )
        raise e