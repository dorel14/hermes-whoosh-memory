

def test_check_thread_keeps_the_agent_context(tmp_path):
    """Contrat Hermes : le contrôle tourne dans un thread qui hérite des contextvars."""
    import contextvars
    import threading

    from whoosh_memory import notes as notes_mod

    var = contextvars.ContextVar("hermes_home_test", default="aucun")
    seen = []
    done = threading.Event()

    def search(query):
        seen.append(var.get())
        done.set()
        return []

    var.set("/profils/lina")
    wn = notes_mod.WorkNotes(session_id="ctx", search=search, feedback=lambda *a: None,
                            log_path=tmp_path / "notes.jsonl")
    wn._schedule("request", "configuration du serveur photos Synology DS920 sauvegarde")
    assert done.wait(5) and seen == ["/profils/lina"]
