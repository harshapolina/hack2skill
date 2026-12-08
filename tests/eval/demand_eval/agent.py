import os

from agents.demand_agent import build_agent

root_agent = build_agent(os.getenv("GEMINI_DEMAND_MODEL", "gemini-2.5-flash"))
