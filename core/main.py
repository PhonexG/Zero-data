import pandas as pd
import numpy as np
from pathlib import Path


def generate_mvp_data():
    print("🚀 Запуск ядра генерації даних...")

    num_records = 10000

    ages = np.random.normal(loc=35, scale=10, size=num_records).astype(int)

    df = pd.DataFrame({
        'id': [f"usr_{i}" for i in range(num_records)],
        'age': ages
    })

    output_path = Path('/app/output/clients.csv')
    df.to_csv(output_path, index=False)
    print(f"✅ Успішно згенеровано {num_records} записів. Файл збережено в {output_path}")


if __name__ == "__main__":
    generate_mvp_data()