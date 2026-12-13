"""The final answer. Validating its arguments against the schema is the whole job."""

from stampp.repository import Repository
from stampp.schemas import Model, VerdictSubmission

Input = VerdictSubmission


class Output(Model):
    accepted: bool


def run(args: VerdictSubmission, repo: Repository) -> Output:
    return Output(accepted=True)
