import os

os.environ.setdefault("DATABASE_URL", "postgresql+psycopg://afba:afba@localhost:5432/afba_test")
os.environ.setdefault("MODEL_DIR", "/tmp/afba_test_models")
