"use client";

import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type FormEvent,
  type KeyboardEvent,
} from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { useI18n } from "@/lib/i18n";
import { HugeiconsIcon } from "@hugeicons/react";
import {
  AlertCircleIcon,
  ArtificialIntelligence01Icon,
  ArrowUp01Icon,
  Loading03Icon,
  Refresh01Icon,
} from "@hugeicons/core-free-icons";

interface AssistantMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  sources?: string[];
}

interface CafeAssistantProps {
  date: string;
  locationId: string;
}

type ModelStatus = "loading" | "ready" | "unavailable";

const sourceLabelKeys = {
  daily_customer_report: "sourceCustomers",
  daily_financial_report: "sourceFinance",
  daily_operations_report: "sourceOperations",
  latest_camera_zone_snapshot: "sourceZones",
  recent_anonymous_crossings: "sourceCrossings",
  daily_sales_report: "sourceSales",
} as const;

function parseJsonBody(body: string): unknown {
  try {
    return JSON.parse(body);
  } catch (caught) {
    if (caught instanceof SyntaxError) return null;
    throw caught;
  }
}

function getErrorMessage(payload: unknown, fallback: string): string {
  if (
    typeof payload === "object"
    && payload !== null
    && "error" in payload
    && typeof payload.error === "string"
  ) {
    return payload.error;
  }
  return fallback;
}

function isChatResponse(
  payload: unknown,
): payload is { answer: string; sources: string[] } {
  return (
    typeof payload === "object"
    && payload !== null
    && "answer" in payload
    && typeof payload.answer === "string"
    && "sources" in payload
    && Array.isArray(payload.sources)
    && payload.sources.every((source) => typeof source === "string")
  );
}

function isStatusResponse(
  payload: unknown,
): payload is { configured: boolean } {
  return (
    typeof payload === "object"
    && payload !== null
    && "configured" in payload
    && typeof payload.configured === "boolean"
  );
}

function MarkdownResponse({ content }: { content: string }) {
  return (
    <ReactMarkdown
      remarkPlugins={[remarkGfm]}
      components={{
        h1: ({ children }) => (
          <h1 className="mb-3 mt-5 text-xl font-semibold first:mt-0">
            {children}
          </h1>
        ),
        h2: ({ children }) => (
          <h2 className="mb-2 mt-4 text-lg font-semibold first:mt-0">
            {children}
          </h2>
        ),
        h3: ({ children }) => (
          <h3 className="mb-2 mt-3 text-base font-semibold first:mt-0">
            {children}
          </h3>
        ),
        p: ({ children }) => (
          <p className="mb-3 leading-7 last:mb-0">{children}</p>
        ),
        ul: ({ children }) => (
          <ul className="mb-3 list-disc space-y-1 ps-5 last:mb-0">
            {children}
          </ul>
        ),
        ol: ({ children }) => (
          <ol className="mb-3 list-decimal space-y-1 ps-5 last:mb-0">
            {children}
          </ol>
        ),
        li: ({ children }) => <li className="leading-7">{children}</li>,
        strong: ({ children }) => (
          <strong className="font-semibold text-foreground">{children}</strong>
        ),
        table: ({ children }) => (
          <div className="my-4 max-w-full overflow-x-auto rounded-lg border">
            <table className="w-full border-collapse text-sm">{children}</table>
          </div>
        ),
        thead: ({ children }) => (
          <thead className="bg-muted/70">{children}</thead>
        ),
        th: ({ children }) => (
          <th className="border-b px-3 py-2 text-start font-medium">
            {children}
          </th>
        ),
        td: ({ children }) => (
          <td className="border-b px-3 py-2 align-top last:border-b-0">
            {children}
          </td>
        ),
        code: ({ children, className }) => (
          <code
            className={
              className
                ? `block overflow-x-auto rounded-lg bg-muted p-3 font-mono text-sm ${className}`
                : "rounded bg-muted px-1.5 py-0.5 font-mono text-[0.9em]"
            }
          >
            {children}
          </code>
        ),
      }}
    >
      {content}
    </ReactMarkdown>
  );
}

export function CafeAssistant({ date, locationId }: CafeAssistantProps) {
  const { locale, t } = useI18n();
  const [messages, setMessages] = useState<AssistantMessage[]>([]);
  const [question, setQuestion] = useState("");
  const [modelStatus, setModelStatus] = useState<ModelStatus>("loading");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [failedQuestion, setFailedQuestion] = useState<string | null>(null);
  const [statusError, setStatusError] = useState<string | null>(null);
  const conversationRef = useRef<HTMLDivElement>(null);
  const nearBottomRef = useRef(true);

  const loadStatus = useCallback(async () => {
    setModelStatus("loading");
    setStatusError(null);
    try {
      const response = await fetch("/api/chat/status", { cache: "no-store" });
      if (!response.ok) throw new Error(t("assistantConnectionError"));
      const payload = await response.json();
      if (!isStatusResponse(payload)) {
        throw new Error(t("assistantConnectionError"));
      }
      setModelStatus(payload.configured ? "ready" : "unavailable");
    } catch (caught) {
      setModelStatus("unavailable");
      setStatusError(
        caught instanceof Error
          ? caught.message
          : t("assistantConnectionError"),
      );
    }
  }, [t]);

  useEffect(() => {
    void Promise.resolve().then(() => loadStatus());
  }, [loadStatus]);

  useEffect(() => {
    const conversation = conversationRef.current;
    if (!conversation || !nearBottomRef.current) return;
    const reduceMotion = window.matchMedia(
      "(prefers-reduced-motion: reduce)",
    ).matches;
    conversation.scrollTo({
      top: conversation.scrollHeight,
      behavior: reduceMotion ? "auto" : "smooth",
    });
  }, [busy, messages]);

  const sendQuestion = async (value: string, appendUser = true) => {
    const text = value.trim();
    if (!text || busy || modelStatus !== "ready") return;
    nearBottomRef.current = true;
    setError(null);
    setFailedQuestion(null);
    setQuestion("");
    if (appendUser) {
      setMessages((previous) => [
        ...previous,
        {
          id: `user-${Date.now()}`,
          role: "user",
          content: text,
        },
      ]);
    }
    setBusy(true);
    try {
      const response = await fetch("/api/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          question: text,
          language: locale,
          date,
          location_id: locationId,
        }),
      });
      const payload = parseJsonBody(await response.text());
      if (!response.ok) {
        throw new Error(getErrorMessage(payload, t("aiRequestFailed")));
      }
      if (!isChatResponse(payload)) throw new Error(t("aiRequestFailed"));
      setMessages((previous) => [
        ...previous,
        {
          id: `assistant-${Date.now()}`,
          role: "assistant",
          content: payload.answer,
          sources: payload.sources,
        },
      ]);
    } catch (caught) {
      setFailedQuestion(text);
      setError(
        caught instanceof Error
          ? caught.message
          : t("assistantConnectionError"),
      );
    } finally {
      setBusy(false);
    }
  };

  const send = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    void sendQuestion(question);
  };

  const handleKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (
      event.key === "Enter"
      && !event.shiftKey
      && !event.nativeEvent.isComposing
    ) {
      event.preventDefault();
      event.currentTarget.form?.requestSubmit();
    }
  };

  return (
    <section
      id="assistant"
      aria-label={t("aiAssistant")}
      className="flex min-h-0 flex-1 flex-col overflow-hidden rounded-[24px] border bg-card shadow-[0_16px_48px_rgba(0,0,0,0.18)]"
    >
      <div
        ref={conversationRef}
        onScroll={() => {
          const conversation = conversationRef.current;
          if (!conversation) return;
          nearBottomRef.current =
            conversation.scrollHeight
              - conversation.scrollTop
              - conversation.clientHeight
            < 120;
        }}
        className="no-scrollbar min-h-0 flex-1 overflow-y-auto"
        aria-live="polite"
        aria-relevant="additions text"
      >
        {messages.length === 0 ? (
          <div className="mx-auto flex min-h-full max-w-3xl flex-col items-center justify-center px-5 py-10 text-center">
            <span className="flex size-12 items-center justify-center rounded-2xl bg-primary/10 text-primary">
              <HugeiconsIcon
                icon={ArtificialIntelligence01Icon}
                className="size-6"
              />
            </span>
            <h2 className="mt-4 text-xl font-semibold sm:text-2xl">
              {t("assistantWelcome")}
            </h2>
            <p className="mt-2 max-w-xl text-sm leading-6 text-muted-foreground sm:text-base">
              {t("assistantWelcomeDescription")}
            </p>

            {modelStatus === "unavailable" && (
              <div
                className="mt-6 max-w-md rounded-xl border border-warning/25 bg-warning/5 p-4 text-start"
                role="status"
              >
                <div className="flex gap-3">
                  <HugeiconsIcon
                    icon={AlertCircleIcon}
                    className="mt-0.5 size-5 shrink-0 text-warning"
                  />
                  <div>
                    <p className="text-sm font-medium">
                      {statusError ?? t("aiNotConfigured")}
                    </p>
                    <Button
                      type="button"
                      variant="outline"
                      size="sm"
                      className="mt-3"
                      onClick={() => void loadStatus()}
                    >
                      <HugeiconsIcon icon={Refresh01Icon} className="size-4" />
                      {t("retry")}
                    </Button>
                  </div>
                </div>
              </div>
            )}
          </div>
        ) : (
          <ol className="mx-auto flex max-w-3xl flex-col gap-7 px-5 py-8 sm:px-6">
            {messages.map((message) => (
              <li
                key={message.id}
                className={`flex items-start gap-3 ${
                  message.role === "user" ? "justify-end" : ""
                }`}
              >
                {message.role === "assistant" && (
                  <span className="mt-1 flex size-8 shrink-0 items-center justify-center rounded-xl bg-primary/10 text-primary">
                    <HugeiconsIcon
                      icon={ArtificialIntelligence01Icon}
                      className="size-4"
                    />
                  </span>
                )}
                <div
                  className={
                    message.role === "user"
                      ? "min-w-0 max-w-[88%] rounded-[18px] rounded-br-md bg-primary px-4 py-3 text-primary-foreground"
                      : "min-w-0 max-w-[88%] rounded-[18px] rounded-bl-md border bg-background/55 px-4 py-3"
                  }
                >
                  {message.role === "assistant" ? (
                    <div className="text-[15px] leading-7">
                      <MarkdownResponse content={message.content} />
                    </div>
                  ) : (
                    <p className="whitespace-pre-wrap break-words text-[15px] leading-7">
                      {message.content}
                    </p>
                  )}
                  {!!message.sources?.length && (
                    <div className="mt-4 border-t pt-3">
                      <p className="mb-2 text-xs font-medium text-muted-foreground">
                        {t("sources")}
                      </p>
                      <ul className="flex flex-wrap gap-2">
                        {message.sources.map((source, sourceIndex) => (
                          <li
                            key={`${source}-${sourceIndex}`}
                            className="rounded-full border bg-muted/40 px-2.5 py-1 text-xs text-muted-foreground"
                          >
                            {t(
                              sourceLabelKeys[
                                source as keyof typeof sourceLabelKeys
                              ] ?? "sources",
                            )}
                          </li>
                        ))}
                      </ul>
                    </div>
                  )}
                </div>
              </li>
            ))}
            {busy && (
              <li className="flex items-start gap-3" role="status">
                <span className="mt-1 flex size-8 shrink-0 items-center justify-center rounded-xl bg-primary/10 text-primary">
                  <HugeiconsIcon
                    icon={ArtificialIntelligence01Icon}
                    className="size-4"
                  />
                </span>
                <div className="flex items-center gap-1.5 rounded-[18px] rounded-bl-md border bg-background/55 px-4 py-3">
                  {[0, 1, 2].map((dot) => (
                    <span
                      key={dot}
                      aria-hidden="true"
                      className="size-1.5 rounded-full bg-muted-foreground motion-safe:animate-pulse"
                      style={{ animationDelay: `${dot * 120}ms` }}
                    />
                  ))}
                  <span className="sr-only">{t("thinking")}</span>
                </div>
              </li>
            )}
          </ol>
        )}

        {error && (
          <div
            className="mx-auto mb-6 max-w-3xl px-5 sm:px-6"
            role="alert"
          >
            <div className="flex items-start gap-3 rounded-xl border border-destructive/30 bg-destructive/5 p-4">
              <HugeiconsIcon
                icon={AlertCircleIcon}
                className="mt-0.5 size-5 shrink-0 text-destructive"
              />
              <div className="min-w-0 flex-1">
                <p className="text-sm text-destructive">{error}</p>
                {failedQuestion && (
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    className="mt-3"
                    onClick={() =>
                      void sendQuestion(failedQuestion, false)
                    }
                    disabled={busy || modelStatus !== "ready"}
                  >
                    <HugeiconsIcon icon={Refresh01Icon} className="size-4" />
                    {t("retry")}
                  </Button>
                )}
              </div>
            </div>
          </div>
        )}
      </div>

      <form
        onSubmit={send}
        className="shrink-0 border-t bg-background/70 px-4 py-4 sm:px-6"
      >
        <div className="mx-auto max-w-3xl">
          <div className="flex items-end gap-2 rounded-[18px] border bg-card p-2 shadow-sm transition-[border-color,box-shadow] focus-within:border-primary/55 focus-within:shadow-[0_0_0_3px_color-mix(in_srgb,var(--primary)_12%,transparent)]">
            <Textarea
              value={question}
              onChange={(event) => setQuestion(event.target.value)}
              onKeyDown={handleKeyDown}
              placeholder={t("askCafe")}
              aria-label={t("askCafe")}
              maxLength={1000}
              rows={1}
              disabled={modelStatus !== "ready" || busy}
              className="max-h-32 min-h-10 resize-none border-0 bg-transparent px-2 py-2 text-[15px] leading-6 shadow-none focus-visible:border-transparent focus-visible:ring-0"
            />
            <Button
              type="submit"
              size="icon-lg"
              className="mb-0.5 rounded-xl"
              aria-label={t("send")}
              title={t("send")}
              disabled={
                modelStatus !== "ready"
                || busy
                || !question.trim()
              }
            >
              <HugeiconsIcon
                icon={busy ? Loading03Icon : ArrowUp01Icon}
                className={busy ? "size-4 motion-safe:animate-spin" : "size-4"}
              />
            </Button>
          </div>
          <p className="mt-2 text-center text-[11px] leading-5 text-muted-foreground sm:text-xs">
            {t("assistantGroundingNotice")}
          </p>
        </div>
      </form>
    </section>
  );
}
