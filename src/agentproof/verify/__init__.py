"""Trusted independent verification. Hidden checks never enter the agent image."""

from agentproof.verify.http import FakeVerifier, HttpVerifier, VerificationResult

__all__ = ["FakeVerifier", "HttpVerifier", "VerificationResult"]
