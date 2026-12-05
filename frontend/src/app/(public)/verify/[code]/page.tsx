import { Suspense } from "react";
import { VerifyPackView } from "@/components/verify/VerifyPackView";

async function VerifyCodeInner({
  params,
}: {
  params: Promise<{ code: string }>;
}) {
  const { code } = await params;
  return <VerifyPackView initialCode={decodeURIComponent(code)} />;
}

export default function VerifyCodePage({
  params,
}: {
  params: Promise<{ code: string }>;
}) {
  return (
    <Suspense fallback={<div className="p-6 text-sm text-ink-muted">…</div>}>
      <VerifyCodeInner params={params} />
    </Suspense>
  );
}
