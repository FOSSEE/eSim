"""Qt QAction forwards checked(bool); never let it replace a method binding."""


def project_action(method):
    if method not in {'new_project','open_project','close_project','workspace'}:
        raise ValueError('Unsupported managed project action')
    def action(window, *signal_args):
        panel = window._managed_panel
        return panel.invoke(getattr(panel,method))
    return action
