"""Visaly web app: a local API and installable web app (PWA) on top of the Rolecraft engine.

Core (API, database, search) runs in one light process. Model work (reading ads, writing
letters) runs as short child processes, one at a time, so the model's memory is returned to
the Mac as soon as each job is done. The same split lets the core move to a server later while
the worker stays on the Mac.
"""
