"""When the form walker's own button names match nothing on a page, it asks the model which
control to use: one small question, only the visible button texts. What the model picked is
saved once it has proved right (forms.learn), so the same page never costs a second question.
"""

from . import hosts


def advisor(host, log=None, invoker=hosts.invoke):
    """A callable for forms.advisor, or None when no model host is available."""
    if not host:
        return None

    def advise(looking_for, controls, context):
        def validate(result):
            label = result.get("label")
            if label is None:
                return {}
            if label not in controls:
                raise ValueError("label must be the exact text of one listed control, or null")
            if result.get("kind") not in ("start", "next", "submit"):
                raise ValueError('kind must be "start", "next" or "submit"')
            return {"label": label, "kind": result["kind"]}

        payload = {"looking_for": looking_for, "page": context, "controls": controls}
        try:
            value, _tier = hosts.ask("guide_browser", payload, validate, host=host,
                                     ref=context.get("site"), log=log, invoker=invoker)
        except (hosts.TaskFailed, hosts.HostError, hosts.HostLimit):
            return None
        return value or None

    return advise
