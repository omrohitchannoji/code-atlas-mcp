# Requests benchmark questions

Source: [Requests v2.32.5](https://github.com/psf/requests/tree/b25c87d7cb8d6a18a37fa12442b5f883f9e41741), commit `b25c87d7cb8d6a18a37fa12442b5f883f9e41741`.

Draft answer key: the target symbols were selected from the pinned source and the 1-based definition ranges were extracted with Python's AST. Q01, Q03, and Q24 were spot-checked against the method bodies in that source. Paths are relative to the Requests repository. Use only the Question column as the search query.

| ID | Question | Expected path | Expected symbol | Lines |
| --- | --- | --- | --- | --- |
| Q01 | Where is `Session.prepare_request` defined? | `src/requests/sessions.py` | `src.requests.sessions.Session.prepare_request` | 457-498 |
| Q02 | Where does Requests reuse a response's redirect destination to build and send the next request? | `src/requests/sessions.py` | `src.requests.sessions.SessionRedirectMixin.resolve_redirects` | 159-280 |
| Q03 | Where does Requests turn an HTTP 4xx or 5xx response into an exception when the caller asks it to check the status? | `src/requests/models.py` | `src.requests.models.Response.raise_for_status` | 999-1026 |
| Q04 | Where does registering a callback append it to the request's list for that hook event? | `src/requests/models.py` | `src.requests.models.RequestHooksMixin.register_hook` | 207-216 |
| Q05 | Where does Requests turn a two-item connection and read timeout tuple into an urllib3 timeout object? | `src/requests/adapters.py` | `src.requests.adapters.HTTPAdapter.send` | 590-696 |
| Q06 | Where is `Session.close` defined? | `src/requests/sessions.py` | `src.requests.sessions.Session.close` | 794-797 |
| Q07 | Where does a session register an adapter for a URL prefix and keep longer prefixes ahead of shorter ones? | `src/requests/sessions.py` | `src.requests.sessions.Session.mount` | 799-808 |
| Q08 | Where does Requests choose a transport adapter by matching the request URL against the session's registered prefixes? | `src/requests/sessions.py` | `src.requests.sessions.Session.get_adapter` | 781-792 |
| Q09 | Where does Requests decide whether to strip the Authorization header when a redirect changes the URL? | `src/requests/sessions.py` | `src.requests.sessions.SessionRedirectMixin.should_strip_auth` | 127-157 |
| Q10 | Where does Requests change a redirected POST to a GET for an HTTP 302 response? | `src/requests/sessions.py` | `src.requests.sessions.SessionRedirectMixin.rebuild_method` | 333-353 |
| Q11 | Where does a session combine environment proxies and certificate settings with the settings supplied for a request? | `src/requests/sessions.py` | `src.requests.sessions.Session.merge_environment_settings` | 750-779 |
| Q12 | Where does a session extract and decode a redirect's Location header? | `src/requests/sessions.py` | `src.requests.sessions.SessionRedirectMixin.get_redirect_target` | 107-125 |
| Q13 | Where is `PreparedRequest.copy` defined? | `src/requests/models.py` | `src.requests.models.PreparedRequest.copy` | 382-391 |
| Q14 | Where does a prepared request reject a URL whose scheme is missing? | `src/requests/models.py` | `src.requests.models.PreparedRequest.prepare_url` | 409-481 |
| Q15 | Where does a prepared request choose between JSON serialization, multipart encoding, and form encoding for its body? | `src/requests/models.py` | `src.requests.models.PreparedRequest.prepare_body` | 494-570 |
| Q16 | Where does Requests apply authentication to a prepared request and then recompute its Content-Length? | `src/requests/models.py` | `src.requests.models.PreparedRequest.prepare_auth` | 588-608 |
| Q17 | Where does `Response.iter_content` read chunks from the underlying response stream? | `src/requests/models.py` | `src.requests.models.Response.iter_content` | 799-855 |
| Q18 | Where does Requests preserve the tail of a partial line between chunks when iterating over response lines? | `src/requests/models.py` | `src.requests.models.Response.iter_lines` | 857-888 |
| Q19 | Where does Requests decode a response body as JSON and wrap a JSON parsing failure in its own exception type? | `src/requests/models.py` | `src.requests.models.Response.json` | 947-980 |
| Q20 | Where does reading `Response.content` gather and cache the body bytes? | `src/requests/models.py` | `src.requests.models.Response.content` | 890-907 |
| Q21 | Where does Requests release the underlying connection when closing a response? | `src/requests/models.py` | `src.requests.models.Response.close` | 1028-1039 |
| Q22 | Where does the HTTP adapter copy the raw urllib3 response's status, headers, and cookies into a Requests response object? | `src/requests/adapters.py` | `src.requests.adapters.HTTPAdapter.build_response` | 336-371 |
| Q23 | Where does `HTTPAdapter` initialize its urllib3 connection pool manager? | `src/requests/adapters.py` | `src.requests.adapters.HTTPAdapter.init_poolmanager` | 216-240 |
| Q24 | Where does the HTTP adapter translate urllib3 read timeout errors into Requests exceptions? | `src/requests/adapters.py` | `src.requests.adapters.HTTPAdapter.send` | 590-696 |
| Q25 | Where does Requests choose an absolute URL or a path-only URL when forwarding a request through a proxy? | `src/requests/adapters.py` | `src.requests.adapters.HTTPAdapter.request_url` | 523-553 |
| Q26 | Where does Requests build the Basic authentication header from a username and password? | `src/requests/auth.py` | `src.requests.auth._basic_auth_str` | 25-66 |
| Q27 | Where does Digest authentication respond to a 401 challenge by sending a new request? | `src/requests/auth.py` | `src.requests.auth.HTTPDigestAuth.handle_401` | 241-283 |
| Q28 | Where does Requests decide whether a URL should bypass proxies based on the `no_proxy` setting? | `src/requests/utils.py` | `src.requests.utils.should_bypass_proxies` | 755-813 |
| Q29 | Where does Requests pick a response encoding based on the Content-Type header? | `src/requests/utils.py` | `src.requests.utils.get_encoding_from_headers` | 529-551 |
| Q30 | Where does Requests run callbacks registered for a named hook event and pass along each callback's replacement value? | `src/requests/hooks.py` | `src.requests.hooks.dispatch_hook` | 22-33 |
