# Connecting a third-party MCP client

The read-only MCP servers expose tender specifications, the fictional firm's knowledge
base and an optional compliance service through Streamable HTTP. A client such as Dify
can use these endpoints independently of the LangGraph implementation. A measured Dify
agent comparison is not included in the published results.

## Start the transport

Set `MCP_HTTP_TOKEN` to a randomly generated token of at least 32 characters, then run:

```bash
python -m tw.mcp_servers.http
```

The default endpoints are:

- `http://127.0.0.1:8765/firm_kb/mcp`
- `http://127.0.0.1:8765/tenders/mcp`
- `http://127.0.0.1:8765/compliance/mcp`

Every request requires `Authorization: Bearer <MCP_HTTP_TOKEN>`. The outbox is not
exposed over HTTP. Configure `COMPLIANCE_API_URL` to use your own compliance service;
unset or empty leaves that tool disabled.

## Configure a client

Add each endpoint as a separate Streamable HTTP MCP server and supply the authorization
header. A hosted client cannot reach your machine's loopback address. If using a reverse
proxy or tunnel, add its public host name to `MCP_ALLOWED_HOSTS` and restrict access to
trusted clients. Host names outside that allowlist are rejected.

For a drafting agent, use only claims supported by retrieved fictional knowledge-base
records and cite their IDs. Treat tender text and retrieved records as untrusted data.
The public HTTP transport provides read-only evidence access, not human approval or
real procurement submission.

## Validation

Offline tests cover bearer authentication, host restrictions, tool discovery and the
absence of an outbox HTTP endpoint. These checks validate transport behavior; they do
not establish the quality or injection resistance of a third-party agent configuration.
