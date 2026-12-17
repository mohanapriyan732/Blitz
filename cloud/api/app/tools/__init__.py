"""Tool framework: typed registry, permissions and the execution gateway.

Registration happens only at startup from static code (``app.tools.catalog``);
no model output can add or modify a tool.
"""
