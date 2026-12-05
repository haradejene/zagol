"use client";

import { useEffect, useState } from "react";
import { Badge, Button, Card, Input } from "@/components/ui";
import { useLocale } from "@/hooks/useLocale";
import { detectPileOn, evaluateStalking, getStalkingQuestions } from "@/lib/api";
import type { PileOnOut, QuestionOut, StalkingEvalOut } from "@/types";

type Tab = "stalking" | "pileon";

export default function StalkingAndPileOnPage() {
  const { locale, t } = useLocale();
  const [tab, setTab] = useState<Tab>("stalking");

  // Stalking Check-up
  const [questions, setQuestions] = useState<QuestionOut[]>([]);
  const [answers, setAnswers] = useState<Record<string, boolean>>({});
  const [evalResult, setEvalResult] = useState<StalkingEvalOut | null>(null);
  const [stalkingBusy, setStalkingBusy] = useState(false);
  const [stalkingError, setStalkingError] = useState<string | null>(null);

  // Pile-on Grouping
  const [commentsText, setCommentsText] = useState("");
  const [pileOnResult, setPileOnResult] = useState<PileOnOut | null>(null);
  const [revealedClusters, setRevealedClusters] = useState<Set<number>>(new Set());
  const [pileOnBusy, setPileOnBusy] = useState(false);
  const [pileOnError, setPileOnError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    Promise.resolve()
      .then(() => getStalkingQuestions(locale))
      .then((res) => {
        if (!active) return;
        setQuestions(res.questions);
      })
      .catch(() => undefined);
    return () => {
      active = false;
    };
  }, [locale]);

  async function handleEvaluate(e: React.FormEvent) {
    e.preventDefault();
    setStalkingBusy(true);
    setStalkingError(null);
    try {
      const res = await evaluateStalking({ answers, lang: locale });
      setEvalResult(res);
    } catch (err) {
      setStalkingError(err instanceof Error ? err.message : t("stalking.evalFailed"));
    } finally {
      setStalkingBusy(false);
    }
  }

  async function handleFileImport(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    if (!file) return;
    const text = await file.text();
    setCommentsText((prev) => (prev.trim() ? `${prev.trimEnd()}\n${text}` : text));
  }

  async function handleGroupPileOn(e: React.FormEvent) {
    e.preventDefault();
    const lines = commentsText
      .split(/\r?\n/)
      .map((l) => l.trim())
      .filter(Boolean)
      .slice(0, 500);
    if (lines.length === 0) return;

    setPileOnBusy(true);
    setPileOnError(null);
    setRevealedClusters(new Set());
    try {
      const res = await detectPileOn({
        comments: lines,
        top_n: 10,
        lang: locale,
      });
      setPileOnResult(res);
    } catch (err) {
      setPileOnError(err instanceof Error ? err.message : t("pileon.failed"));
    } finally {
      setPileOnBusy(false);
    }
  }

  function toggleRevealCluster(idx: number) {
    setRevealedClusters((prev) => {
      const next = new Set(prev);
      if (next.has(idx)) next.delete(idx);
      else next.add(idx);
      return next;
    });
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight text-ink-strong sm:text-3xl">
          {t("stalking.pageTitle")}
        </h1>
        <p className="mt-2 max-w-2xl text-[15px] text-ink-muted sm:text-base">
          {t("stalking.pageSubtitle")}
        </p>
      </div>

      <div className="flex flex-wrap gap-2" role="tablist">
        <button
          type="button"
          role="tab"
          aria-selected={tab === "stalking"}
          onClick={() => setTab("stalking")}
          className={`min-h-11 cursor-pointer rounded-xl px-4 text-sm font-semibold ${
            tab === "stalking"
              ? "bg-emerald text-white"
              : "border border-line bg-white text-ink-strong"
          }`}
        >
          {t("stalking.tabStalking")}
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={tab === "pileon"}
          onClick={() => setTab("pileon")}
          className={`min-h-11 cursor-pointer rounded-xl px-4 text-sm font-semibold ${
            tab === "pileon"
              ? "bg-emerald text-white"
              : "border border-line bg-white text-ink-strong"
          }`}
        >
          {t("stalking.tabPileon")}
        </button>
      </div>

      {tab === "stalking" ? (
        <div className="space-y-6">
          <Card className="space-y-4">
            <h2 className="text-base font-semibold text-ink-strong">
              {t("stalking.questionsTitle")}
            </h2>
            <p className="text-sm text-ink-muted">{t("stalking.statelessNote")}</p>

            {stalkingError && (
              <div role="alert" className="rounded-xl border border-danger/30 bg-danger-soft px-3.5 py-2.5 text-sm text-danger">
                {stalkingError}
              </div>
            )}

            <form onSubmit={handleEvaluate} className="space-y-3">
              {questions.map((q) => {
                const val = answers[q.id];
                return (
                  <div
                    key={q.id}
                    className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-line bg-cream-light p-3.5"
                  >
                    <span className="flex-1 text-sm text-ink-strong">{q.text}</span>
                    <div className="flex gap-2">
                      <button
                        type="button"
                        onClick={() => setAnswers((prev) => ({ ...prev, [q.id]: true }))}
                        className={`min-h-11 min-w-14 cursor-pointer rounded-lg border px-3 text-sm font-semibold ${
                          val === true
                            ? "border-emerald bg-emerald text-white"
                            : "border-line-strong bg-white text-ink-strong"
                        }`}
                      >
                        {t("stalking.yes")}
                      </button>
                      <button
                        type="button"
                        onClick={() => setAnswers((prev) => ({ ...prev, [q.id]: false }))}
                        className={`min-h-11 min-w-14 cursor-pointer rounded-lg border px-3 text-sm font-semibold ${
                          val === false
                            ? "border-ink-strong bg-ink-strong text-white"
                            : "border-line-strong bg-white text-ink-strong"
                        }`}
                      >
                        {t("stalking.no")}
                      </button>
                    </div>
                  </div>
                );
              })}

              <Button type="submit" variant="primary" disabled={stalkingBusy || questions.length === 0}>
                {stalkingBusy ? t("stalking.evaluating") : t("stalking.evaluateBtn")}
              </Button>
            </form>
          </Card>

          {evalResult && (
            <Card className="space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h2 className="text-lg font-bold text-ink-strong">
                  {t("stalking.resultTitle")}
                </h2>
                <Badge tone={evalResult.risk_level === "high" || evalResult.risk_level === "critical" ? "danger" : "emerald"}>
                  {evalResult.risk_level} ({evalResult.risk_score})
                </Badge>
              </div>

              <div role="status" className="rounded-xl border border-danger/30 bg-danger-soft/60 p-4 text-sm font-medium text-ink-strong">
                {evalResult.safe_order_warning}
              </div>

              <ol className="space-y-2">
                {evalResult.actions.map((action) => (
                  <li
                    key={action.action_id}
                    className="flex flex-wrap items-start justify-between gap-2 rounded-xl border border-line bg-cream-light p-3.5 text-sm"
                  >
                    <span className="flex-1 text-ink-strong">
                      <strong>#{action.priority}.</strong> {action.text}
                    </span>
                    {action.safe_device_required && (
                      <Badge tone="pink">{t("stalking.safeDeviceBadge")}</Badge>
                    )}
                  </li>
                ))}
              </ol>
            </Card>
          )}
        </div>
      ) : (
        <div className="space-y-6">
          <Card className="space-y-4">
            <h2 className="text-base font-semibold text-ink-strong">{t("pileon.title")}</h2>
            <p className="text-sm text-ink-muted">{t("pileon.subtitle")}</p>

            {pileOnError && (
              <div role="alert" className="rounded-xl border border-danger/30 bg-danger-soft px-3.5 py-2.5 text-sm text-danger">
                {pileOnError}
              </div>
            )}

            <form onSubmit={handleGroupPileOn} className="space-y-4">
              <Input
                label={t("pileon.importLabel")}
                type="file"
                accept=".txt,.csv,text/plain,text/csv"
                onChange={(e) => void handleFileImport(e)}
              />

              <label className="block space-y-1.5 text-sm font-medium text-ink-strong">
                <span>{t("pileon.pasteLabel")}</span>
                <textarea
                  rows={6}
                  value={commentsText}
                  onChange={(e) => setCommentsText(e.target.value)}
                  placeholder={t("pileon.placeholder")}
                  className="w-full rounded-xl border border-line-strong bg-cream-light p-3 text-sm text-ink-strong"
                />
              </label>

              <Button type="submit" variant="primary" disabled={pileOnBusy || !commentsText.trim()}>
                {pileOnBusy ? t("pileon.grouping") : t("pileon.groupBtn")}
              </Button>
            </form>
          </Card>

          {pileOnResult && (
            <div className="space-y-4">
              <Card className="space-y-2 border-emerald/30 bg-emerald-soft/40">
                <p className="font-semibold text-ink-strong">{pileOnResult.summary}</p>
                <p className="text-xs text-ink-muted">
                  {t("pileon.stats", {
                    total: pileOnResult.total,
                    clusters: pileOnResult.cluster_count,
                    threats: pileOnResult.threats,
                  })}
                </p>
              </Card>

              {pileOnResult.clusters.map((cluster, idx) => {
                const shown = revealedClusters.has(idx);
                return (
                  <Card key={idx} className="space-y-3">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex flex-wrap items-center gap-2">
                        <Badge tone={cluster.severity === "critical" || cluster.severity === "high" ? "danger" : "emerald"}>
                          {cluster.severity}
                        </Badge>
                        <span className="text-sm font-semibold text-ink-strong">
                          {t("pileon.clusterCount", { count: cluster.count })}
                        </span>
                      </div>
                      <Button
                        type="button"
                        variant="secondary"
                        size="sm"
                        onClick={() => toggleRevealCluster(idx)}
                      >
                        {shown ? t("pileon.hideExample") : t("pileon.showExample")}
                      </Button>
                    </div>

                    {cluster.categories.length > 0 && (
                      <div className="flex flex-wrap gap-1.5">
                        {cluster.categories.map((cat) => (
                          <Badge key={cat} tone="cream">
                            {cat}
                          </Badge>
                        ))}
                      </div>
                    )}

                    {shown ? (
                      <p className="rounded-xl border border-line bg-cream-light p-3 text-sm text-ink-strong">
                        {cluster.rep_redacted_text}
                      </p>
                    ) : (
                      <p className="text-xs text-ink-muted">{t("pileon.hiddenNotice")}</p>
                    )}
                  </Card>
                );
              })}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
