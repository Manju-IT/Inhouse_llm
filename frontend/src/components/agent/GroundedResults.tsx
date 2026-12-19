import { Card } from "../primitives/Card";
import { Button } from "../primitives/Button";
import { Badge } from "../primitives/Badge";

type Data = Record<string, unknown>;
const record = (value: unknown): Data => value && typeof value === "object" && !Array.isArray(value) ? value as Data : {};
const rows = (value: unknown): Data[] => Array.isArray(value) ? value.map(record) : [];
const str = (v: unknown): string => typeof v === "string" ? v : "";
const safeId = (v: unknown): string | null => typeof v === "string" && /^[A-Za-z0-9_=.\-+/:%]+$/.test(v) && v.length <= 500 ? v : null;
function safeLink(value: unknown, provider?: string): string | null {
  if (typeof value !== "string") return null;
  try {
    const u = new URL(value);
    if (!["http:", "https:"].includes(u.protocol) || u.username || u.password) return null;
    if (provider === "gmail" && (u.protocol !== "https:" || u.hostname !== "mail.google.com")) return null;
    if (provider === "outlook" && (u.protocol !== "https:" || !["outlook.office.com", "outlook.office365.com", "outlook.live.com", "outlook.com", "outlook.cloud.microsoft"].includes(u.hostname))) return null;
    return u.href;
  } catch { return null; }
}
function Source({ url, provider }: {url: unknown; provider?: string}) {
  const href = safeLink(url, provider);
  return <div className="text-xs break-all text-fg-muted select-all">
    {href ? <a className="underline" href={href} target="_blank" rel="noopener noreferrer">Open original ↗</a> : null}
    {str(url) && <div>{str(url)}</div>}
  </div>;
}
function TextBody({ value }: {value: unknown}) {
  return <pre className="max-h-80 overflow-auto whitespace-pre-wrap break-words text-sm select-text border border-border rounded p-2">{str(value) || "No visible text returned."}</pre>;
}
export function GroundedResults({ tool, data, disabled, onAction }: {tool: string; data: Data; disabled: boolean; onAction: (instruction: string) => void}) {
  if (tool === "integrations.discover_attachments") {
    const candidates = rows(data.candidates);
    const provider = str(data.provider);
    const account = Number(data.account_id);
    return <Card className="space-y-2"><h3 className="text-sm font-semibold">Attachment candidates ({candidates.length})</h3>
      <div className="text-xs text-fg-muted">{String(data.inspected ?? 0)} messages inspected · {String(data.skipped ?? 0)} skipped · {str(data.reason)}</div>
      {data.complete !== true && <Badge tone="warning">Incomplete coverage</Badge>}
      {candidates.map((c, i) => {
        const item = safeId(c.item_id), attachment = safeId(c.attachment_id);
        return <div key={i} className="border border-border rounded p-2 space-y-1">
          <div className="text-sm font-medium break-all">{str(c.filename)}</div>
          <div className="text-xs text-fg-muted break-words">{str(c.title)} · {str(c.mime_type)} {typeof c.size_bytes === "number" ? "· " + c.size_bytes.toLocaleString() + " bytes" : ""}</div>
          {item && attachment && ["gmail","outlook"].includes(provider) && Number.isInteger(account) && account > 0 && <Button size="sm" variant="secondary" disabled={disabled} onClick={() => onAction(`download ${provider} attachment "${attachment}" from message "${item}" using account ${account}`)}>Download and extract text</Button>}
        </div>;
      })}
    </Card>;
  }
  if (tool === "search.federated") {
    const groups = rows(data.groups);
    return <Card className="space-y-3"><h3 className="text-sm font-semibold">Cross-source results</h3>
      <div className="text-sm">{str(data.query)} · {String(data.total_returned ?? 0)} distinct matches</div>
      <div className="text-xs text-fg-muted">{String(data.searched ?? 0)} searched · {String(data.skipped ?? 0)} skipped · {String(data.failed ?? 0)} failed. Results are bounded; index and mailbox coverage may be incomplete.</div>
      {groups.map((g,i) => <div className="border border-border rounded p-2 space-y-2" key={i}>
        <div className="flex gap-2 items-center flex-wrap"><strong className="text-sm">{str(g.source)} {g.account_id ? "· Account " + String(g.account_id) : ""}</strong><Badge tone={g.status === "searched" ? "success" : "warning"}>{str(g.status)}</Badge></div>
        {g.status !== "searched" ? <p className="text-sm">{str(g.message)}</p> :
          str(g.source).startsWith("files:") ? <>{record(g.data).coverage_complete === false && <p className="text-xs text-fg-muted">Live filename coverage incomplete. {Array.isArray(record(g.data).warnings) ? (record(g.data).warnings as unknown[]).map(str).join(" ") : ""}</p>}{rows(record(g.data).results).length === 0 && <p className="text-sm">No matches returned.</p>}
            {rows(record(g.data).results).map((f,j) => <div className="border border-border rounded p-2 space-y-1" key={j}><div className="text-sm font-medium break-all">{str(f.filename)}</div><div className="text-xs break-all select-all">{str(f.path)}</div>
              {rows(f.snippets).map((s,k) => <div className="text-xs whitespace-pre-wrap break-words" key={k}>{str(s.location_label)} {str(s.text)}</div>)}
              {str(f.path) && !/["\r\n]/.test(str(f.path)) && <div className="flex gap-2"><Button size="sm" variant="secondary" disabled={disabled} onClick={() => onAction(`reveal file "${str(f.path)}"`)}>Show in Explorer</Button><Button size="sm" variant="secondary" disabled={disabled} onClick={() => onAction(`open file "${str(f.path)}"`)}>Open file</Button></div>}
            </div>)}
          </> : <GroundedResults tool={str(g.tool)} data={record(g.data)} disabled={disabled} onAction={onAction}/>}
      </div>)}
    </Card>;
  }
  if (tool === "browser.list_tabs") {
    const tabs = rows(data.items);
    return <Card className="space-y-2"><h3 className="text-sm font-semibold">Dedicated browser tabs ({tabs.length})</h3>
      {tabs.length === 0 && <p className="text-sm">{data.session_id ? "No tabs are open." : "No dedicated browser session is running. Ask to open a URL."}</p>}
      {tabs.map((t,i) => <div key={str(t.tab_id) || i} className="border border-border rounded p-2 space-y-1"><div className="flex gap-2 items-center flex-wrap"><span className="text-sm font-medium">{str(t.title) || str(t.url) || "Untitled tab"}</span>{t.is_active === true && <Badge tone="info">Active</Badge>}</div><Source url={t.url}/><div className="text-xs text-fg-muted">{str(t.tab_id)}</div></div>)}
      <p className="text-xs text-fg-muted">Only tabs managed by PersonalOS are shown, not tabs from unrelated Chrome or Edge windows.</p>
    </Card>;
  }
  if (["browser.visit_and_observe", "browser.observe", "browser.read_text"].includes(tool)) {
    const obs = data.observation ? record(data.observation) : data;
    const fields = rows(data.search_fields);
    return <Card className="space-y-2"><h3 className="text-sm font-semibold">Webpage observation</h3><div className="font-medium text-sm break-words">{str(obs.title) || "(untitled page)"}</div><Source url={obs.url}/>
      {data.search_field_found === false && <Badge tone="warning">No visible search field identified</Badge>}
      {fields.length > 0 && <div className="space-y-1"><h4 className="text-sm font-medium">Search fields ({fields.length})</h4>{fields.map((f,i) => <div className="border border-border rounded p-2 text-sm" key={i}><div>{str(f.name) || str(f.aria_label) || str(f.placeholder) || "Search input"}</div><span className="text-xs text-fg-muted">{str(f.role)} · {str(f.input_type) || "input"} · element {String(f.index ?? i)}</span></div>)}</div>}
      {obs.truncated_text === true || obs.truncated === true ? <Badge tone="warning">Text truncated</Badge> : null}
      <TextBody value={obs.visible_text}/><p className="text-xs text-fg-muted">Captured page text, not an AI summary. Dynamic elements and hidden content may not be present.</p>
    </Card>;
  }
  const match = /^integrations\.(gmail|outlook)_(search|read_message|list_attachments|retrieve_attachment)$/.exec(tool);
  if (tool === "integrations.open_original") return <Card className="space-y-2"><h3 className="text-sm font-semibold">Original mailbox item</h3><Source url={data.url} provider={str(data.provider)}/></Card>;
  if (!match) return null;
  const [, provider, op] = match;
  const account = typeof data.account_id === "number" && Number.isSafeInteger(data.account_id) && data.account_id > 0 ? data.account_id : null;
  const actions = (hit: Data) => {
    const id = safeId(hit.item_id);
    if (!id || account === null) return null;
    return <div className="flex gap-2 flex-wrap"><Button size="sm" variant="secondary" disabled={disabled} onClick={() => onAction(`read ${provider} message "${id}" using account ${account}`)}>Read message</Button>
      {<Button size="sm" variant="secondary" disabled={disabled} onClick={() => onAction(`list attachments for ${provider} message "${id}" using account ${account}`)}>List attachments</Button>}
    </div>;
  };
  const attachments = rows(data.attachments);
  const item = safeId(data.item_id);
  return <Card className="space-y-3">
    <h3 className="text-sm font-semibold">{provider === "gmail" ? "Gmail" : "Outlook"} · {op === "search" ? "Search results" : op === "read_message" ? "Message" : op === "list_attachments" ? "Attachments" : "Downloaded attachment"}</h3>
    <p className="text-xs text-fg-muted">{str(data.account_email) || (account ? `Account ${account}` : "")}</p>
    {op === "search" && <><p className="text-sm">{rows(data.hits).length} returned · {str(data.query) || "Attachment filter"}</p>
      {rows(data.hits).length === 0 && <p className="text-sm">No matches in this returned result set. Try fewer keywords or check the selected account.</p>}
      {rows(data.hits).map((h,i) => <div key={i} className="border border-border rounded p-3 space-y-2">
        <div className="font-medium text-sm break-words">{str(h.title) || "(no subject)"}</div>
        <div className="text-xs text-fg-muted break-words">{str(h.sender)} · {str(h.received_at)}</div>
        <div className="text-sm whitespace-pre-wrap break-words">{str(h.snippet)}</div>
        {h.has_attachments === true && <Badge tone="info">Has attachments</Badge>}
        <Source url={h.url} provider={provider}/>{actions(h)}
      </div>)}
      <p className="text-xs text-fg-muted">Bounded provider search; additional or unindexed matches may exist. No messages were sent or deleted.</p>
    </>}
    {op === "read_message" && <><div className="font-medium text-sm">{str(data.title)}</div><p className="text-xs text-fg-muted">{str(data.sender)} · {str(data.received_at)}</p><Source url={data.url} provider={provider}/>{data.body_truncated === true && <Badge tone="warning">Body truncated</Badge>}<TextBody value={data.body_text}/></>}
    {(op === "read_message" || op === "list_attachments") && <><h4 className="text-sm font-medium">Attachments ({attachments.length})</h4>
      {attachments.map((a,i) => {const id = safeId(a.attachment_id); return <div key={i} className="border border-border rounded p-2 space-y-1"><div className="text-sm break-all">{str(a.filename) || "(unnamed)"}</div><div className="text-xs text-fg-muted">{str(a.mime_type)} · {String(a.size_bytes ?? "?")} bytes</div>{account !== null && item && id && <Button size="sm" variant="secondary" disabled={disabled} onClick={() => onAction(`download ${provider} attachment "${id}" from message "${item}" using account ${account}`)}>Download attachment</Button>}</div>;})}
      {attachments.length === 0 && <p className="text-sm">No attachments returned.</p>}</>}
    {op === "retrieve_attachment" && <><div className="text-sm font-medium break-all">{str(data.filename)}</div><div className="text-xs font-mono break-all select-all">{str(data.local_path)}</div><div className="text-xs text-fg-muted">Extraction: {str(data.extraction_status)}</div>{data.truncated === true && <Badge tone="warning">Extracted text truncated</Badge>}{str(data.extraction_error) && <div className="text-xs text-fg-muted">{str(data.extraction_error)}</div>}{str(data.extracted_text) && <TextBody value={data.extracted_text}/>}</>}
  </Card>;
}
