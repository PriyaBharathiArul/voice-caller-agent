"""Builds LLM stream chunks shaped like LiveKit's, for testing output filters."""

from livekit.agents import llm


def chunk(text: str) -> llm.ChatChunk:
    return llm.ChatChunk(id="test", delta=llm.ChoiceDelta(role="assistant", content=text))
