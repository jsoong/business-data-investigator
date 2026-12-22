"""The local page. It listens on this computer only, and every page comes from a saved run."""

import os

from flask import Flask, Response, abort, redirect, request

from . import config, render, simulate, store
from .load_checks import BadData
from .loop import CannotAsk, ask
from .model import LiveModel


def create_app():
    app = Flask(__name__, static_folder=None)
    app.config["TRUSTED_HOSTS"] = [config.HOST, "localhost"]  # so another site's address can't be pointed at this page

    @app.get("/")
    def home():
        saved = sorted(map(store.read, store.all_runs()), key=lambda run: run["asked_at"], reverse=True)
        chosen = {"question": request.args.get("question", ""), "data": request.args.get("data", config.DEFAULT_DATA)}
        return render.fill("home.html", saved=saved, has_key=os.environ.get(config.API_KEY_NAME, "").strip(), key_name=config.API_KEY_NAME, **chosen)

    @app.post("/ask")
    def ask_question():
        here = request.host_url.rstrip("/")
        if request.headers.get("Origin", here) != here:  # a form on another site could spend the owner's credit
            abort(403)
        question, parent, data = (request.form.get(name, default).strip() for name, default in (("question", ""), ("parent", ""), ("data", config.DEFAULT_DATA)))
        if not question or data not in config.DATABASES:
            return _message("Nothing was asked", "Write a question, and choose one of the two datasets.", 400)
        run = ask(question, LiveModel(), data, _conversation(parent) if parent else [])
        store.save(run, config.RUNS)
        return redirect(f"/run/{run['id']}", 303)

    @app.get("/run/<path:run>")
    def show(run):
        return render.answer_page(_conversation(run))

    @app.get("/replay/<path:run>")
    def replay(run):
        original = _conversation(run)[-1]
        runs, differences = store.rerun(run)
        return render.answer_page(runs, original=original, differences=[field for field, *_ in differences])

    @app.get("/raw-join")
    def raw_join():
        return render.fill("raw_join.html", **simulate.raw_join(config.DATABASES["seed"]))

    @app.get("/export/<any(html, json):ending>/<path:run>")
    def export(ending, run):
        runs = _conversation(run)
        attached = {"Content-Disposition": f'attachment; filename="{render.file_name(runs[-1], ending)}"'}
        return Response(render.exports(runs)[ending], mimetype={"html": "text/html", "json": "application/json"}[ending], headers=attached)

    app.register_error_handler(store.NoRun, lambda error: _message("There is no such answer", error, 404))
    app.register_error_handler(CannotAsk, lambda error: _message("This follow-up can’t be asked", error, 409))
    app.register_error_handler(BadData, lambda error: _message("The data breaks a rule, so nothing can be answered", error, 409))
    return app


def _conversation(run):
    """The page opens only what is under runs/, though a command may name any path."""
    path = os.path.abspath(config.RUNS / f"{run}.json")
    if not (os.path.isfile(path) and path.startswith(f"{config.RUNS}{os.sep}")):
        raise store.NoRun(f"There is no saved run called {run}.")
    return store.conversation(path)


def _message(title, message, code):
    return render.fill("message.html", title=title, message=str(message)), code
