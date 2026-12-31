"""Ranking input shared by training and inference. Roles are host data."""
def candidate(role,prior,fact):
    return role + " task. " + prior + " " + fact
MISSING="Unresolved reference. Ask which task to continue."
