from fastapi import FastAPI


def create_app() -> FastAPI:
    return FastAPI(title="edu-studio")


app = create_app()
