import { useMemo, useState } from "react";
import { Search as SearchIcon } from "lucide-react";
import { useCapabilities, useSearch, useSearchProviders } from "../api/queries";
import type { SearchRequest } from "../api/types";
import {
  SearchFilters,
  DEFAULT_FILTERS,
  type FiltersState,
} from "../components/search/SearchFilters";
import { SearchResultCard } from "../components/search/SearchResultCard";
import { Badge } from "../components/primitives/Badge";
import { Button } from "../components/primitives/Button";
import { Card } from "../components/primitives/Card";
import { EmptyState } from "../components/primitives/EmptyState";
import { Input } from "../components/primitives/Input";
import { Spinner } from "../components/primitives/Spinner";
import { notify } from "../lib/notify";

function parseList(input: string): string[] | undefined {
  const items = input
    .split(",")
    .map((s) => s.trim().toLowerCase())
    .filter(Boolean);
  return items.length > 0 ? items : undefined;
}

function parseNumber(input: string): number | undefined {
  const parsed = Number.parseInt(input, 10);
  return Number.isNaN(parsed) ? undefined : parsed;
}

export default function SearchPage() {
  const [query, setQuery] = useState("");
  const [filters, setFilters] = useState<FiltersState>(DEFAULT_FILTERS);
  const [submittedQuery, setSubmittedQuery] = useState<string>("");

  const search = useSearch();
  const providers = useSearchProviders();
  const capabilities = useCapabilities();

  const semanticEnabled = capabilities.data?.features.semantic_search === true;

  const buildRequest = (): SearchRequest => {
    const req: SearchRequest = {
      query,
      mode: filters.mode,
      limit: 50,
      offset: 0,
      file_kinds: filters.fileKinds.length > 0 ? filters.fileKinds : null,
      document_kinds:
        filters.documentKinds.length > 0 ? filters.documentKinds : null,
      extensions: parseList(filters.extensions) ?? null,
      min_size_bytes: parseNumber(filters.minSizeBytes) ?? null,
      max_size_bytes: parseNumber(filters.maxSizeBytes) ?? null,
      modified_after: filters.modifiedAfter
        ? new Date(`${filters.modifiedAfter}T00:00:00Z`).toISOString()
        : null,
      modified_before: filters.modifiedBefore
        ? new Date(`${filters.modifiedBefore}T23:59:59Z`).toISOString()
        : null,
      enable_semantic: filters.enableSemantic && semanticEnabled ? true : null,
      snippets: filters.snippets,
    };
    return req;
  };

  const runSearch = async () => {
    const trimmed = query.trim();
    if (!trimmed) return;
    setSubmittedQuery(trimmed);
    try {
      await search.mutateAsync(buildRequest());
    } catch (err) {
      notify.error(err instanceof Error ? err.message : "Search failed.");
    }
  };

  const results = search.data;
  const error = search.error;

  const providerLabel = useMemo(() => {
    if (!providers.data) return null;
    const selected = providers.data.providers.find(
      (p) => p.name === providers.data?.preferred,
    );
    if (!selected) {
      return `${providers.data.preferred}`;
    }
    return `${selected.name}${selected.available ? "" : " (unavailable)"}`;
  }, [providers.data]);

  return (
    <div className="max-w-5xl mx-auto space-y-4">
      <header>
        <h1 className="text-xl font-semibold">Unified Search</h1>
        <p className="text-sm text-fg-muted">
          Search live local filenames or indexed document content. Results are ranked by
          filename match, keyword relevance, and semantic similarity when enabled.
        </p>
      </header>

      <Card className="space-y-2">
        <form
          onSubmit={(e) => {
            e.preventDefault();
            void runSearch();
          }}
          className="flex gap-2"
        >
          <Input
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Search local files, documents and code…"
            maxLength={500}
          />
          <Button
            type="submit"
            variant="primary"
            loading={search.isPending}
            disabled={query.trim().length === 0}
          >
            <SearchIcon size={14} /> Search
          </Button>
        </form>
        <div className="flex flex-wrap gap-2 text-xs text-fg-muted">
          {(results?.provider || providerLabel) ? (
            <Badge tone="neutral">provider: {results?.provider || providerLabel}</Badge>
          ) : null}
          {results ? (
            <>
              <Badge tone="info">{results.mode}</Badge>
              <span>{results.total} results</span>
              {results.semantic_used ? (
                <Badge tone="success">semantic</Badge>
              ) : null}
            </>
          ) : null}
        </div>
        {results?.warnings?.map((warning, i) => (
          <p key={i} className="text-sm text-fg-muted">{warning}</p>
        ))}
        {results?.roots_searched && (
          <p className="text-xs text-fg-muted">Search scope: {results.roots_searched.join(" · ") || "No enabled approved folders"}</p>
        )}
        {results?.coverage_complete === false && (
          <p className="text-xs text-fg-muted">Coverage is incomplete or depends on indexed content.</p>
        )}
      </Card>

      <div className="grid grid-cols-1 md:grid-cols-4 gap-4">
        <aside className="md:col-span-1">
          <SearchFilters
            value={filters}
            onChange={setFilters}
            semanticEnabled={semanticEnabled}
          />
        </aside>
        <main className="md:col-span-3 space-y-3">
          {search.isPending ? (
            <Spinner label={`Searching for “${submittedQuery}”…`} />
          ) : null}
          {error ? (
            <Card className="border-danger/40">
              <p className="text-sm text-danger">
                {error instanceof Error ? error.message : "Search failed."}
              </p>
            </Card>
          ) : null}
          {!search.isPending && !error && !results && submittedQuery === "" ? (
            <EmptyState
              title="Search your indexed files"
              body="Type a query above. Add or manage indexed folders from the Knowledge page."
            />
          ) : null}
          {results && results.results.length === 0 ? (
            <EmptyState
              title="No results"
              body="Try a different query or broaden the filters. If the Knowledge page shows zero indexed files, run an index pass first."
            />
          ) : null}
          {results?.results.map((result) => (
            <SearchResultCard key={result.path} result={result} />
          ))}
        </main>
      </div>
    </div>
  );
}