"""Background workers.

Phase 1 delivers :mod:`task_runner` as a fully functional polling interface.
The application does not start it in Phase 1; Phase 3 (agent intelligence)
provides a processor and starts the runner from the application lifespan.
"""