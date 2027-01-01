# Local media MCP

stdio server exposing local-only FFmpeg/FFprobe tools. Install its isolated dependencies using `pip install -r services/mcp_media/requirements.txt`, then run `python -m services.mcp_media.server`. FFmpeg and FFprobe must be installed separately. Tool arguments are paths, so configure the desktop MCP client to launch this process locally and never expose stdio tools as an unauthenticated network service.
