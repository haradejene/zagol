"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import {
  ArrowLeft,
  ArrowRight,
  Lock,
  Menu,
  X,
} from "lucide-react";
import { LanguageSwitcher } from "@/components/layout/LanguageSwitcher";
import { InstallAppButton } from "@/components/layout/InstallAppButton";
import { useLocale } from "@/hooks/useLocale";
import { useQuickExit } from "@/hooks/useQuickExit";
import { HalftoneStory } from "./HalftoneStory";

const SHELL_LOGO_SRC =
  "/assets/aistudio/47525ec03a3c4724e625faea0da6685dafe5cfa4__4__69e89b86.png";
const HAND_PHONE_SRC =
  "/assets/aistudio/75e93a45603a43f647ac2da080c2045e5cfcf1e6_fa98e634.png";

// Labels are locale keys.
const NAV_LINKS = [
  { label: "home.nav.home", href: "#top" },
  { label: "home.nav.about", href: "#about" },
  { label: "home.nav.faq", href: "#faq" },
  { label: "home.nav.impact", href: "#impact" },
  { label: "home.nav.login", href: "/login" },
];

const TESTIMONIAL_CARDS = [
  {
    name: "Selam",
    initials: "S",
    quote: "home.testimonials.selam",
  },
  {
    name: "Bontu",
    initials: "B",
    quote: "home.testimonials.bontu",
  },
  {
    name: "Hanna",
    initials: "H",
    quote: "home.testimonials.hanna",
  },
  {
    name: "Tigist",
    initials: "T",
    quote: "home.testimonials.tigist",
  },
];

const ABOUT_SLIDES = [
  {
    body: "home.about.missionBody",
    caption: "home.about.missionCaption",
  },
  {
    body: "home.about.privacyBody",
    caption: "home.about.privacyCaption",
  },
  {
    body: "home.about.localBody",
    caption: "home.about.localCaption",
  },
];

const FAQ_CARDS = [
  {
    number: "01",
    question: "home.faq.q1",
    answer: "home.faq.a1",
  },
  {
    number: "02",
    question: "home.faq.q2",
    answer: "home.faq.a2",
  },
  {
    number: "03",
    question: "home.faq.q3",
    answer: "home.faq.a3",
  },
  {
    number: "04",
    question: "home.faq.q4",
    answer: "home.faq.a4",
  },
];

const FOOTER_COLUMNS = [
  [
    { label: "home.nav.home", href: "#top" },
    { label: "home.nav.about", href: "#about" },
    { label: "home.nav.impact", href: "#impact" },
    { label: "home.nav.faq", href: "#faq" },
  ],
  [
    { label: "nav.detector", href: "/detector" },
    { label: "nav.guides", href: "/guides" },
    { label: "home.footer.photoHash", href: "/dashboard/photo-protection" },
    { label: "dash.nav.evidence", href: "/dashboard/evidence" },
  ],
  [
    { label: "home.nav.login", href: "/login" },
    { label: "nav.register", href: "/register" },
    { label: "nav.dashboard", href: "/dashboard" },
    { label: "dash.nav.assistantShort", href: "/dashboard/assistant" },
  ],
  [
    { label: "nav.privacy", href: "/privacy" },
    { label: "dash.nav.shareInbox", href: "/dashboard/share-target" },
    { label: "dash.nav.telegram", href: "/dashboard/telegram" },
    { label: "dash.nav.settings", href: "/dashboard/settings" },
  ],
  [
    { label: "dash.nav.community", href: "/dashboard/community" },
    { label: "nav.admin", href: "/admin" },
    { label: "admin.nav.referrals", href: "/admin/referrals" },
    { label: "home.footer.emergency", href: "tel:991" },
  ],
];

// Deterministic speckled dots for the organic spray-edge transition from white into #EC5677
const SPECKLE_DOTS = Array.from({ length: 220 }, (_, i) => {
  const x = ((i * 73.13 + (i % 7) * 19.7) % 1440).toFixed(1);
  const progress = (i % 20) / 20;
  const y = (6 + progress * progress * 34 + ((i * 11) % 6)).toFixed(1);
  const r = (1.4 + ((i * 17) % 10) * 0.28).toFixed(1);
  return { x, y, r };
});

export function HomeLanding() {
  const router = useRouter();
  const { triggerQuickExit } = useQuickExit();
  const { locale, setLocale, t } = useLocale();
  const heroSectionRef = useRef<HTMLDivElement | null>(null);
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const [quickSnippet, setQuickSnippet] = useState("");
  const [aboutIndex, setAboutIndex] = useState(0);
  // Default active FAQ card = index 2 (3rd card) matching exact #078673 emerald position in mockup
  const [activeFaqIndex, setActiveFaqIndex] = useState(2);
  // Hero foreground fade-up state driven by HalftoneStory hand-off
  const [heroRevealed, setHeroRevealed] = useState(false);
  const [isStaticStory, setIsStaticStory] = useState(false);
  const [isStoryPink, setIsStoryPink] = useState(false);
  // Keeps navbar readable over both the light blush halftone hero and the pink sections below
  const [scrolled, setScrolled] = useState(false);
  const [overBlushHero, setOverBlushHero] = useState(true);

  const handleHeroRevealChange = useCallback(
    (revealed: boolean, isStatic: boolean, isPinkBackdrop = false) => {
      setHeroRevealed(revealed);
      setIsStaticStory(isStatic);
      setIsStoryPink(isPinkBackdrop);
    },
    [],
  );

  useEffect(() => {
    let rafId = 0;
    const checkBand = () => {
      rafId = 0;
      const heroEl = heroSectionRef.current;
      if (!heroEl) return;
      const rect = heroEl.getBoundingClientRect();
      if (isStaticStory) {
        setOverBlushHero(rect.top > 80);
      } else {
        setOverBlushHero(!isStoryPink && !heroRevealed);
      }
      setScrolled(window.scrollY > 12);
    };
    const onScroll = () => {
      if (rafId === 0) {
        rafId = window.requestAnimationFrame(checkBand);
      }
    };
    checkBand();
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => {
      if (rafId !== 0) {
        window.cancelAnimationFrame(rafId);
      }
      window.removeEventListener("scroll", onScroll);
    };
  }, [heroRevealed, isStaticStory, isStoryPink]);

  function handleQuickCheckSubmit(e: React.FormEvent) {
    e.preventDefault();
    router.push("/detector");
  }

  function handlePrevAbout() {
    setAboutIndex((prev) => (prev === 0 ? ABOUT_SLIDES.length - 1 : prev - 1));
  }

  function handleNextAbout() {
    setAboutIndex((prev) => (prev === ABOUT_SLIDES.length - 1 ? 0 : prev + 1));
  }

  const currentAbout = ABOUT_SLIDES[aboutIndex];
  const heroForegroundRevealClass = heroRevealed
    ? "opacity-100 translate-y-0"
    : "opacity-0 translate-y-7 pointer-events-none";

  return (
    <div id="top" className="min-h-screen overflow-x-clip bg-white text-[#1F181B]">
      {/* ============================================================
          FIXED TRANSPARENT NAVBAR OVER STORY & HERO
          Exact 1440px Figma measurements preserved:
          - Zagol Logo: 117×40, top 54px, left 44px
          - Pages Nav: top 55px, centered between logo and CTA
          - Check message now CTA Button: top 41px, right 44px
         ============================================================ */}
      <header
        className={`@container pointer-events-none fixed top-0 right-0 left-0 z-50 transition-all duration-200 ${
          scrolled
            ? overBlushHero
              ? "bg-[#FDF2F4]/80 backdrop-blur-md shadow-[0_4px_20px_rgba(31,24,27,0.06)]"
              : "bg-[#EC5677]/80 backdrop-blur-md shadow-[0_4px_20px_rgba(31,24,27,0.10)]"
            : "bg-transparent"
        }`}
      >
        {/* Desktop / Tablet Fixed Bar (md+) */}
        <div className="relative mx-auto hidden h-[calc(var(--u)*118)] w-full max-w-[1440px] [--u:min(calc(100cqw/1440),1px)] md:block">
          {/* Header Logo: width 117, height 40, top 54px, left 44px */}
          <Link
            href="/"
            aria-label={t("home.homeLink")}
            className={`pointer-events-auto absolute top-[calc(var(--u)*54)] left-[calc(var(--u)*44)] inline-flex h-[calc(var(--u)*40)] w-[calc(var(--u)*117)] items-center justify-between text-[length:calc(var(--u)*29)] font-black leading-none tracking-[0.02em] opacity-100 transition-colors duration-200 select-none ${
              overBlushHero ? "text-[#EC5775]" : "text-[#F0DCCB]"
            }`}
          >
            <span>ZAG</span>
            <span className="inline-flex h-[calc(var(--u)*31)] w-[calc(var(--u)*31)] shrink-0 items-center justify-center">
              <img
                src={SHELL_LOGO_SRC}
                alt=""
                aria-hidden="true"
                referrerPolicy="no-referrer"
                className="h-full w-full object-contain drop-shadow-[0_1px_2px_rgba(0,0,0,0.12)]"
              />
            </span>
            <span>L</span>
          </Link>

          {/* Pages Nav: top 55px, centered between logo and CTA */}
          <nav
            aria-label={t("common.primaryNav")}
            className="pointer-events-auto absolute top-[calc(var(--u)*55)] right-[calc(var(--u)*450)] left-[calc(var(--u)*200)] flex h-[calc(var(--u)*39)] items-center justify-center gap-[calc(var(--u)*36)] opacity-100"
          >
            {NAV_LINKS.map((item) => {
              const cls = `whitespace-nowrap text-[length:calc(var(--u)*26)] font-bold leading-none transition-opacity duration-150 hover:opacity-80 ${
                overBlushHero ? "text-[#EC5775]" : "text-[#F0DCCB]"
              }`;
              return item.href.startsWith("/") ? (
                <Link key={item.href} href={item.href} className={cls}>
                  {t(item.label)}
                </Link>
              ) : (
                <a key={item.href} href={item.href} className={cls}>
                  {t(item.label)}
                </a>
              );
            })}
          </nav>

          <div className="pointer-events-auto absolute top-[calc(var(--u)*52)] right-[calc(var(--u)*290)]">
            <LanguageSwitcher locale={locale} onChange={setLocale} />
          </div>

          {/* Primary CTA Button: Top Right (#078673 fill, #F0DCCB text) */}
          <Link
            href="/detector"
            className="pointer-events-auto absolute top-[calc(var(--u)*41)] right-[calc(var(--u)*44)] inline-flex h-[calc(var(--u)*66)] min-w-[calc(var(--u)*228)] items-center justify-center rounded-[calc(var(--u)*14)] bg-[#078673] px-[calc(var(--u)*24)] text-[length:calc(var(--u)*22)] font-bold whitespace-nowrap text-[#F0DCCB] shadow-[0_6px_18px_rgba(7,134,115,0.28)] transition-colors duration-150 hover:bg-[#056B5B]"
          >
            {t("home.cta.checkNow")}
          </Link>
        </div>

        {/* Mobile Fixed Bar (< md) */}
        <div className="px-5 pt-5 pb-3 md:hidden">
          <div className="flex items-center justify-between gap-3">
            <Link
              href="/"
              aria-label={t("home.homeLink")}
              className={`pointer-events-auto inline-flex h-[40px] w-[117px] shrink-0 items-center justify-between text-[26px] font-black leading-none transition-colors duration-200 ${
                overBlushHero ? "text-[#EC5775]" : "text-[#F0DCCB]"
              }`}
            >
              <span>ZAG</span>
              <span className="inline-flex h-[28px] w-[28px] items-center justify-center">
                <img
                  src={SHELL_LOGO_SRC}
                  alt=""
                  aria-hidden="true"
                  referrerPolicy="no-referrer"
                  className="h-full w-full object-contain"
                />
              </span>
              <span>L</span>
            </Link>

            <div className="pointer-events-auto flex items-center gap-2.5">
              <Link
                href="/detector"
                className="inline-flex min-h-[42px] items-center justify-center rounded-xl bg-[#078673] px-4 text-xs font-bold whitespace-nowrap text-[#F0DCCB] sm:text-sm"
              >
                {t("home.cta.checkNow")}
              </Link>
              <button
                type="button"
                onClick={() => setMobileMenuOpen((prev) => !prev)}
                aria-label={t("common.menu")}
                aria-expanded={mobileMenuOpen}
                className="inline-flex h-[42px] w-[42px] cursor-pointer items-center justify-center rounded-xl bg-[#D43F62] text-[#F0DCCB]"
              >
                {mobileMenuOpen ? <X size={20} /> : <Menu size={20} />}
              </button>
            </div>
          </div>

          {mobileMenuOpen && (
            <nav
              aria-label={t("dash.mobileNav")}
              className="pointer-events-auto mt-3 flex flex-col gap-1.5 rounded-2xl border border-[#F0DCCB]/30 bg-[#D23C5F] p-3.5 shadow-lg"
            >
              {NAV_LINKS.map((item) =>
                item.href.startsWith("/") ? (
                  <Link
                    key={item.href}
                    href={item.href}
                    onClick={() => setMobileMenuOpen(false)}
                    className="rounded-xl px-3 py-2 text-base font-bold text-[#F0DCCB]"
                  >
                    {t(item.label)}
                  </Link>
                ) : (
                  <a
                    key={item.href}
                    href={item.href}
                    onClick={() => setMobileMenuOpen(false)}
                    className="rounded-xl px-3 py-2 text-base font-bold text-[#F0DCCB]"
                  >
                    {t(item.label)}
                  </a>
                ),
              )}
              <div className="px-3 pt-1">
                <LanguageSwitcher locale={locale} onChange={setLocale} />
              </div>
              <InstallAppButton variant="menu" />
            </nav>
          )}
        </div>
      </header>

      {/* ============================================================
          OPENING SECTION: 600VH SCROLL-DRIVEN HALFTONE PARTICLE STORY
         ============================================================ */}
      <HalftoneStory onHeroRevealChange={handleHeroRevealChange} />

      {/* ============================================================
          SECTION 1: EXISTING HERO — Unchanged, overlapping bottom 100dvh
          of the 600vh story track so ZAGOL cross-fade unpins with zero jump
         ============================================================ */}
      <div
        ref={heroSectionRef}
        className={`relative z-20 transition-opacity duration-500 ${
          isStaticStory
            ? "mt-0 opacity-100"
            : heroRevealed
              ? "-mt-[100dvh] opacity-100"
              : "pointer-events-none -mt-[100dvh] opacity-0"
        }`}
      >
        {/* Desktop / Tablet Exact Proportional Artboard (md+) */}
        <section className="@container relative hidden w-full overflow-hidden bg-white md:block">
          <div className="relative mx-auto h-[calc(var(--u)*1368)] w-full max-w-[1440px] [--u:min(calc(100cqw/1440),1px)]">
            {/* Ellipse 2: 1812×1812 at top -460px, left -186px */}
            <div
              aria-hidden="true"
              className="pointer-events-none absolute top-[calc(var(--u)*-460)] left-[calc(var(--u)*-186)] z-0 h-[calc(var(--u)*1812)] w-[calc(var(--u)*1812)] rounded-full bg-gradient-to-b from-[#EC5677] to-[#EC5677]"
            />

            {/* Giant Edge-to-Edge Background ZAGOL Watermark (#F0DCCB3B) — always aligned with Story Scene 6 */}
            <div
              aria-hidden="true"
              className="pointer-events-none absolute top-[calc(var(--u)*146)] right-0 left-0 z-10 overflow-hidden text-center select-none"
            >
              <p className="w-full text-center text-[length:calc(var(--u)*342)] font-black uppercase leading-[0.88] tracking-[0.04em] text-[#F0DCCB3B]">
                ZAGOL
              </p>
            </div>

            {/* Left Sculpted Cream Card + Overlapping Shell Emblem */}
            <div
              className={`absolute top-[calc(var(--u)*456)] left-[calc(var(--u)*68)] z-20 w-[calc(var(--u)*224)] transition-[opacity,transform] duration-700 ease-out ${heroForegroundRevealClass}`}
            >
              <div className="relative pt-[calc(var(--u)*76)]">
                <div className="pointer-events-none absolute top-0 left-1/2 z-20 h-[calc(var(--u)*172)] w-[calc(var(--u)*172)] -translate-x-1/2 select-none">
                  <img
                    src={SHELL_LOGO_SRC}
                    alt={t("home.alt.shell")}
                    referrerPolicy="no-referrer"
                    className="h-full w-full object-contain drop-shadow-[0_6px_14px_rgba(120,25,50,0.16)]"
                  />
                </div>
                <div className="relative z-10 rounded-tr-[calc(var(--u)*56)] bg-[#E8D2BE] px-[calc(var(--u)*20)] pt-[calc(var(--u)*108)] pb-[calc(var(--u)*26)] shadow-[0_14px_32px_rgba(140,30,60,0.12)]">
                  <p className="text-[length:calc(var(--u)*15.5)] font-semibold leading-[1.42] text-white [text-shadow:0_1px_2px_rgba(115,82,58,0.28)]">
                    {t("home.hero.tagline")}
                  </p>
                </div>
              </div>
            </div>

            {/* Hand Holding iPhone Image: width 492, height 845, top 328px, left 446px */}
            <div
              className={`pointer-events-none absolute top-[calc(var(--u)*328)] left-[calc(var(--u)*446)] z-20 h-[calc(var(--u)*845)] w-[calc(var(--u)*492)] transition-[opacity,transform] duration-700 ease-out select-none ${heroForegroundRevealClass}`}
            >
              <img
                src={HAND_PHONE_SRC}
                alt={t("home.alt.phone")}
                referrerPolicy="no-referrer"
                className="h-full w-full object-contain drop-shadow-[0_24px_40px_rgba(92,16,38,0.22)] [mask-image:linear-gradient(to_bottom,black_74%,transparent_97%)] [-webkit-mask-image:linear-gradient(to_bottom,black_74%,transparent_97%)]"
              />
            </div>

            {/* Upper Floating White Callout: 100+ users who trust Zagol */}
            <div
              className={`absolute top-[calc(var(--u)*438)] left-[calc(var(--u)*762)] z-30 flex items-center gap-[calc(var(--u)*12)] rounded-full bg-white py-[calc(var(--u)*10)] pr-[calc(var(--u)*22)] pl-[calc(var(--u)*12)] shadow-[0_10px_28px_rgba(92,16,38,0.18)] transition-[opacity,transform] duration-700 delay-75 ease-out ${heroForegroundRevealClass}`}
            >
              <div className="flex -space-x-[calc(var(--u)*10)]" aria-hidden="true">
                <span className="inline-flex h-[calc(var(--u)*36)] w-[calc(var(--u)*36)] items-center justify-center rounded-full border-2 border-white bg-[#D9D9D9] text-[length:calc(var(--u)*11)] font-bold text-[#706066]">
                  S
                </span>
                <span className="inline-flex h-[calc(var(--u)*36)] w-[calc(var(--u)*36)] items-center justify-center rounded-full border-2 border-white bg-[#CFCFCF] text-[length:calc(var(--u)*11)] font-bold text-[#706066]">
                  B
                </span>
                <span className="inline-flex h-[calc(var(--u)*36)] w-[calc(var(--u)*36)] items-center justify-center rounded-full border-2 border-white bg-[#DFDFDF] text-[length:calc(var(--u)*11)] font-bold text-[#706066]">
                  H
                </span>
              </div>
              <div className="leading-tight">
                <p className="text-[length:calc(var(--u)*14)] font-medium whitespace-nowrap text-[#1F181B]">
                  <span className="text-[length:calc(var(--u)*19)] font-extrabold tabular-nums text-[#078673]">
                    100+
                  </span>{" "}
                  {t("home.hero.usersTrust")}
                </p>
                <p className="text-[length:calc(var(--u)*13)] font-semibold text-[#3A2F33]">
                  Zagol
                </p>
              </div>
            </div>

            {/* Lower Floating White Callout: Padlock + your data is safe with us! */}
            <div
              className={`absolute top-[calc(var(--u)*748)] left-[calc(var(--u)*726)] z-30 flex items-center gap-[calc(var(--u)*12)] rounded-full bg-white py-[calc(var(--u)*10)] pr-[calc(var(--u)*22)] pl-[calc(var(--u)*10)] shadow-[0_10px_28px_rgba(92,16,38,0.18)] transition-[opacity,transform] duration-700 delay-100 ease-out ${heroForegroundRevealClass}`}
            >
              <span className="inline-flex h-[calc(var(--u)*40)] w-[calc(var(--u)*40)] shrink-0 items-center justify-center rounded-full bg-[#078673] text-white">
                <Lock className="h-[calc(var(--u)*19)] w-[calc(var(--u)*19)]" strokeWidth={2.3} />
              </span>
              <p className="text-[length:calc(var(--u)*14)] font-semibold leading-snug whitespace-nowrap text-[#1F181B]">
                {t("home.hero.safe1")}
                <br />
                {t("home.hero.safe2")}
              </p>
            </div>

            {/* Right Translucent Rose-Cream Panel */}
            <div
              className={`absolute top-[calc(var(--u)*512)] right-[calc(var(--u)*14)] z-20 w-[calc(var(--u)*368)] border-[1.5px] border-[#F0DCCB]/85 bg-[#F0DCCB]/35 p-[calc(var(--u)*22)] backdrop-blur-[2px] transition-[opacity,transform] duration-700 delay-75 ease-out ${heroForegroundRevealClass}`}
            >
              <p className="text-[length:calc(var(--u)*13)] font-bold tracking-[0.06em] text-[#F0DCCB] uppercase">
                {t("home.hero.quickTitle")}
              </p>
              <p className="mt-[calc(var(--u)*8)] text-[length:calc(var(--u)*14.5)] leading-relaxed text-[#FFF8F2]">
                {t("home.hero.quickBody")}
              </p>
              <form
                onSubmit={handleQuickCheckSubmit}
                className="mt-[calc(var(--u)*16)] space-y-[calc(var(--u)*12)]"
              >
                <input
                  type="text"
                  value={quickSnippet}
                  onChange={(e) => setQuickSnippet(e.target.value)}
                  placeholder={t("home.hero.pastePlaceholder")}
                  aria-label={t("home.hero.pasteLabel")}
                  className="h-[calc(var(--u)*44)] w-full rounded-[calc(var(--u)*8)] border border-[#F0DCCB]/70 bg-white/90 px-[calc(var(--u)*14)] text-[length:calc(var(--u)*13.5)] font-medium text-[#1F181B] placeholder:text-[#706066] focus:border-[#078673] focus:outline-none"
                />
                <button
                  type="submit"
                  className="inline-flex h-[calc(var(--u)*44)] w-full cursor-pointer items-center justify-center gap-[calc(var(--u)*6)] rounded-[calc(var(--u)*8)] bg-[#078673] px-[calc(var(--u)*16)] text-[length:calc(var(--u)*13.5)] font-bold text-[#F0DCCB] transition-colors hover:bg-[#056B5B]"
                >
                  {t("home.hero.openDetector")}
                  <ArrowRight className="h-[calc(var(--u)*15)] w-[calc(var(--u)*15)]" />
                </button>
              </form>
            </div>

            {/* Primary Center CTA: Check a message now (#078673 fill, #F0DCCB text) */}
            <Link
              href="/detector"
              className={`absolute top-[calc(var(--u)*1148)] left-1/2 z-30 inline-flex h-[calc(var(--u)*96)] -translate-x-1/2 items-center justify-center rounded-[calc(var(--u)*16)] bg-[#078673] px-[calc(var(--u)*44)] text-[length:calc(var(--u)*30)] font-extrabold tracking-[0.01em] whitespace-nowrap text-[#F0DCCB] shadow-[0_14px_30px_rgba(7,134,115,0.34)] transition-[opacity,transform,background-color] duration-700 delay-150 ease-out hover:scale-[1.015] hover:bg-[#056B5B] ${heroForegroundRevealClass}`}
            >
              {t("home.cta.checkMessage")}
            </Link>
          </div>
        </section>

        {/* Mobile Responsive Hero (< md) */}
        <section className="relative overflow-hidden bg-white md:hidden">
          {/* Mobile Circular Pink Backdrop */}
          <div
            aria-hidden="true"
            className="pointer-events-none absolute -top-[280px] left-1/2 z-0 h-[1260px] w-[1260px] -translate-x-1/2 rounded-full bg-gradient-to-b from-[#EC5677] to-[#EC5677]"
          />

          <div className="relative z-10 px-5 pt-[82px] pb-20">
            {/* Mobile Giant ZAGOL Watermark (matches two-line on <400px phones, single-line on >=400px) */}
            <p
              aria-hidden="true"
              className="mt-[calc(16vh-82px)] text-center text-[34vw] font-black uppercase leading-[0.92] tracking-[0.04em] text-[#F0DCCB3B] select-none min-[400px]:hidden"
            >
              ZAG
              <br />
              OL
            </p>
            <p
              aria-hidden="true"
              className="hidden text-center text-[22vw] font-black uppercase leading-[0.86] tracking-[0.04em] text-[#F0DCCB3B] select-none min-[400px]:block"
            >
              ZAGOL
            </p>

            {/* Mobile Hand + Floating Callouts */}
            <div
              className={`relative mx-auto -mt-10 max-w-[320px] transition-[opacity,transform] duration-700 ease-out ${heroForegroundRevealClass}`}
            >
              <img
                src={HAND_PHONE_SRC}
                alt={t("home.alt.phone")}
                referrerPolicy="no-referrer"
                className="mx-auto block w-full object-contain [mask-image:linear-gradient(to_bottom,black_74%,transparent_97%)] [-webkit-mask-image:linear-gradient(to_bottom,black_74%,transparent_97%)]"
              />
              <div className="absolute top-[10%] right-0 flex items-center gap-2 rounded-full bg-white py-1.5 pr-3.5 pl-2 shadow-md">
                <div className="flex -space-x-2" aria-hidden="true">
                  <span className="h-6 w-6 rounded-full border-2 border-white bg-[#D9D9D9]" />
                  <span className="h-6 w-6 rounded-full border-2 border-white bg-[#CFCFCF]" />
                  <span className="h-6 w-6 rounded-full border-2 border-white bg-[#DFDFDF]" />
                </div>
                <p className="text-[11px] font-medium leading-tight text-[#1F181B]">
                  <span className="text-sm font-extrabold text-[#078673]">100+</span>{" "}
                  {t("home.hero.usersTrust")} Zagol
                </p>
              </div>
              <div className="absolute top-[52%] right-0 flex items-center gap-2 rounded-full bg-white py-1.5 pr-3.5 pl-2 shadow-md">
                <span className="inline-flex h-7 w-7 items-center justify-center rounded-full bg-[#078673] text-white">
                  <Lock size={14} />
                </span>
                <p className="text-[11px] font-semibold leading-tight text-[#1F181B]">
                  {t("home.hero.safe1")}
                  <br />
                  {t("home.hero.safe2")}
                </p>
              </div>
            </div>

            {/* Mobile Primary CTA */}
            <div
              className={`-mt-8 flex justify-center transition-[opacity,transform] duration-700 delay-150 ease-out ${heroForegroundRevealClass}`}
            >
              <Link
                href="/detector"
                className="inline-flex min-h-[54px] items-center justify-center rounded-xl bg-[#078673] px-8 text-lg font-extrabold text-[#F0DCCB] shadow-lg"
              >
                {t("home.cta.checkMessage")}
              </Link>
            </div>
          </div>
        </section>
      </div>

      {/* ============================================================
          SECTION 2: HORIZONTAL CREAM TESTIMONIAL STRIP ON WHITE
          (Exact match to Screenshot 1 bottom strip)
         ============================================================ */}
      <section
        aria-label={t("home.voices")}
        className="w-full bg-white pt-6 pb-10 sm:pt-8 sm:pb-12"
      >
        <div className="mx-auto max-w-[1520px] px-4 sm:px-6">
          <div className="grid grid-cols-1 gap-6 sm:grid-cols-2 lg:grid-cols-4">
            {TESTIMONIAL_CARDS.map((item) => (
              <article
                key={item.name}
                className="flex min-h-[112px] items-center gap-4 bg-[#EAD6C2] px-4 py-4"
              >
                <div
                  aria-hidden="true"
                  className="flex h-[74px] w-[74px] shrink-0 items-center justify-center rounded-full bg-white text-xl font-extrabold text-[#EC5677]"
                >
                  {item.initials}
                </div>
                <div className="min-w-0">
                  <p className="text-[17px] font-bold leading-snug text-white [text-shadow:0_1px_2px_rgba(115,82,58,0.22)]">
                    {item.name}
                  </p>
                  <p className="mt-0.5 text-[13.5px] font-semibold leading-snug text-white/95 [text-shadow:0_1px_2px_rgba(115,82,58,0.2)]">
                    {t(item.quote)}
                  </p>
                </div>
              </article>
            ))}
          </div>
        </div>
      </section>

      {/* ============================================================
          SPECKLED TRANSITION EDGE: White -> #EC5677 Pink Canvas
         ============================================================ */}
      <div
        aria-hidden="true"
        className="relative -mb-px w-full overflow-hidden bg-white leading-none"
      >
        <svg
          viewBox="0 0 1440 44"
          preserveAspectRatio="none"
          className="block h-[26px] w-full sm:h-[38px]"
        >
          {SPECKLE_DOTS.map((dot, idx) => (
            <circle
              key={idx}
              cx={dot.x}
              cy={dot.y}
              r={dot.r}
              fill="#EC5677"
            />
          ))}
          <rect x="0" y="34" width="1440" height="12" fill="#EC5677" />
        </svg>
      </div>

      {/* ============================================================
          CONTINUOUS #EC5677 PINK CANVAS: About Zagol -> FAQ -> Impact -> Footer
         ============================================================ */}
      <div className="relative bg-[#EC5677]">
        {/* ------------------------------------------------------------
            SECTION 3: ABOUT ZAGOL (Exact match to Screenshot 2)
           ------------------------------------------------------------ */}
        <section
          id="about"
          className="scroll-mt-4 px-5 pt-10 pb-20 sm:px-10 sm:pt-14 sm:pb-28"
        >
          <div className="mx-auto max-w-[1280px]">
            {/* Giant "About Zagol" Display Heading in #F0DCCB3B-tinted cream */}
            <h2 className="text-center font-black tracking-tight text-[#F0DCCB]/45 select-none text-[clamp(3.25rem,10.5vw,8.75rem)] leading-[0.95]">
              {t("home.about.title")}
            </h2>

            {/* Carousel Row: Left Emerald Arrow — Sculpted Cream Card + Shell — Right Emerald Arrow */}
            <div className="relative mx-auto mt-6 flex max-w-[1160px] items-center justify-between gap-4 sm:mt-8 sm:gap-8">
              {/* Left Circular #078673 Button */}
              <button
                type="button"
                onClick={handlePrevAbout}
                aria-label={t("home.about.prev")}
                className="inline-flex h-12 w-12 shrink-0 cursor-pointer items-center justify-center rounded-full bg-[#078673] text-white shadow-[0_8px_22px_rgba(7,134,115,0.32)] transition-transform duration-150 hover:scale-105 hover:bg-[#056B5B] sm:h-[76px] sm:w-[76px]"
              >
                <ArrowLeft className="h-6 w-6 sm:h-9 sm:w-9" strokeWidth={2} />
              </button>

              {/* Center Sculpted Cream Card with Overlapping Shell Emblem */}
              <div className="relative mx-auto w-full max-w-[640px] pt-[78px] sm:pt-[110px]">
                {/* Shell Emblem overlapping the top edge */}
                <div className="pointer-events-none absolute top-0 left-1/2 z-20 h-[168px] w-[168px] -translate-x-1/2 select-none sm:h-[236px] sm:w-[236px]">
                  <img
                    src={SHELL_LOGO_SRC}
                    alt={t("home.alt.shell")}
                    referrerPolicy="no-referrer"
                    className="h-full w-full object-contain drop-shadow-[0_10px_24px_rgba(120,25,50,0.18)]"
                  />
                </div>

                {/* Sculpted #F0DCCB Cream Card (sharp TL/BL/BR, big curved TR) */}
                <div className="relative z-10 min-h-[340px] rounded-tr-[72px] bg-[#EEDAC6] px-7 pt-[112px] pb-12 shadow-[0_18px_40px_rgba(125,25,52,0.14)] sm:min-h-[430px] sm:rounded-tr-[96px] sm:px-14 sm:pt-[148px] sm:pb-16">
                  <p className="text-[20px] font-bold leading-[1.35] text-white [text-shadow:0_1px_2px_rgba(115,82,58,0.24)] sm:text-[29px] sm:leading-[1.32]">
                    {t(currentAbout.body)}
                  </p>

                  {/* Subtle slide indicator */}
                  <div className="mt-8 flex items-center justify-between text-xs font-bold tracking-[0.08em] text-white/85 uppercase">
                    <span>{t(currentAbout.caption)}</span>
                    <div className="flex items-center gap-2">
                      {ABOUT_SLIDES.map((slide, idx) => (
                        <button
                          key={slide.caption}
                          type="button"
                          onClick={() => setAboutIndex(idx)}
                          aria-label={t("home.about.goTo", { n: idx + 1 })}
                          className={`h-2.5 cursor-pointer rounded-full transition-all duration-150 ${
                            idx === aboutIndex
                              ? "w-7 bg-[#078673]"
                              : "w-2.5 bg-white/75 hover:bg-white"
                          }`}
                        />
                      ))}
                    </div>
                  </div>
                </div>
              </div>

              {/* Right Circular #078673 Button */}
              <button
                type="button"
                onClick={handleNextAbout}
                aria-label={t("home.about.next")}
                className="inline-flex h-12 w-12 shrink-0 cursor-pointer items-center justify-center rounded-full bg-[#078673] text-white shadow-[0_8px_22px_rgba(7,134,115,0.32)] transition-transform duration-150 hover:scale-105 hover:bg-[#056B5B] sm:h-[76px] sm:w-[76px]"
              >
                <ArrowRight className="h-6 w-6 sm:h-9 sm:w-9" strokeWidth={2} />
              </button>
            </div>
          </div>
        </section>

        {/* ------------------------------------------------------------
            SECTION 4: FAQ — 4 Tall Vertical Rectangles (Cream / Cream / #078673 / Cream)
            (Exact match to Screenshot 3)
           ------------------------------------------------------------ */}
        <section
          id="faq"
          className="scroll-mt-4 pt-6 pb-24 sm:pt-10 sm:pb-32"
        >
          <div className="mx-auto max-w-[1440px]">
            {/* Giant Centered "FAQ" Heading */}
            <h2 className="text-center font-black tracking-tight text-[#F0DCCB]/45 select-none text-[clamp(3.6rem,11.5vw,9.5rem)] leading-[0.95]">
              {t("home.nav.faq")}
            </h2>

            {/* 4 Tall Vertical Cards spanning edge-to-edge */}
            <div className="mt-10 grid grid-cols-1 gap-6 px-5 sm:mt-14 sm:grid-cols-2 lg:grid-cols-4 lg:gap-8 lg:px-8">
              {FAQ_CARDS.map((card, idx) => {
                const isActive = idx === activeFaqIndex;
                return (
                  <button
                    key={card.number}
                    type="button"
                    onClick={() => setActiveFaqIndex(idx)}
                    aria-expanded={isActive}
                    className={`group flex min-h-[360px] w-full cursor-pointer flex-col justify-between p-7 text-left transition-colors duration-200 sm:min-h-[430px] sm:p-8 ${
                      isActive
                        ? "bg-[#078673] text-[#F0DCCB] shadow-[0_18px_38px_rgba(7,134,115,0.28)]"
                        : "bg-[#F0DCCB] text-[#1F181B] hover:bg-[#F5E5D7]"
                    }`}
                  >
                    <div>
                      <span
                        className={`text-sm font-black tabular-nums tracking-[0.08em] ${
                          isActive ? "text-[#F0DCCB]/75" : "text-[#EC5677]"
                        }`}
                      >
                        {card.number}
                      </span>
                      <h3
                        className={`mt-4 text-xl font-extrabold leading-snug sm:text-2xl ${
                          isActive ? "text-[#F0DCCB]" : "text-[#1F181B]"
                        }`}
                      >
                        {t(card.question)}
                      </h3>

                      {isActive ? (
                        <p className="mt-5 text-[15px] font-medium leading-relaxed text-[#F0DCCB]/95">
                          {t(card.answer)}
                        </p>
                      ) : (
                        <p className="mt-5 text-sm leading-relaxed text-[#5A4B50]">
                          {t(card.answer)}
                        </p>
                      )}
                    </div>

                    <span
                      className={`mt-6 inline-flex items-center gap-1.5 text-xs font-bold tracking-[0.05em] uppercase ${
                        isActive ? "text-white" : "text-[#078673]"
                      }`}
                    >
                      {isActive ? t("home.faq.selected") : t("home.faq.read")}
                      <ArrowRight size={14} />
                    </span>
                  </button>
                );
              })}
            </div>
          </div>
        </section>

        {/* ------------------------------------------------------------
            SECTION 5: IMPACT — Interlocking Bauhaus Cross Layout
            (Exact match to Screenshot 4: Left Cream "Impact" bar,
             Vertical Cream column with Pink cutout window, Right #078673 block)
           ------------------------------------------------------------ */}
        <section
          id="impact"
          className="scroll-mt-4 py-12 sm:py-20"
        >
          <div className="mx-auto w-full max-w-[1440px]">
            {/* Desktop / Tablet Exact Interlocking 3x3 Cross Grid */}
            <div className="grid grid-cols-1 md:grid-cols-[52%_24%_24%] md:grid-rows-[minmax(190px,auto)_minmax(220px,auto)_minmax(190px,auto)]">
              {/* Row 1, Col 1: Empty Pink Space */}
              <div className="hidden md:block" aria-hidden="true" />

              {/* Row 1, Col 2: Top Vertical Cream Block */}
              <div className="flex flex-col justify-between bg-[#F0DCCB] p-7 sm:p-9">
                <p className="text-4xl font-black tabular-nums text-[#EC5677] sm:text-5xl">
                  100+
                </p>
                <div className="mt-4">
                  <p className="text-base font-extrabold text-[#1F181B]">
                    {t("home.impact.usersTitle")}
                  </p>
                  <p className="mt-1 text-xs font-medium leading-relaxed text-[#5A4B50]">
                    {t("home.impact.usersBody")}
                  </p>
                </div>
              </div>

              {/* Row 1, Col 3: Empty Pink Space */}
              <div className="hidden md:block" aria-hidden="true" />

              {/* Row 2, Col 1: Wide Left Cream Bar with Giant Pink "Impact" */}
              <div className="flex items-center bg-[#F0DCCB] px-6 py-10 sm:px-12 md:py-12">
                <h2 className="font-black tracking-tight text-[#EC5677] leading-none text-[clamp(3.6rem,9.5vw,8.2rem)]">
                  {t("home.nav.impact")}
                </h2>
              </div>

              {/* Row 2, Col 2: Framed Pink Cutout Window inside the Cream Cross */}
              <div className="flex items-center justify-center bg-[#F0DCCB] p-5 sm:p-6">
                <div className="flex h-full min-h-[150px] w-full flex-col justify-between bg-[#EC5677] p-5 text-[#F0DCCB]">
                  <p className="text-3xl font-black tabular-nums sm:text-4xl">
                    0
                  </p>
                  <p className="text-xs font-bold leading-snug sm:text-sm">
                    {t("home.impact.photosBody")}
                  </p>
                </div>
              </div>

              {/* Row 2, Col 3: Bold #078673 Emerald Green Right Block */}
              <div className="flex flex-col justify-between bg-[#078673] p-7 text-[#F0DCCB] sm:p-9">
                <p className="text-4xl font-black tabular-nums sm:text-5xl">
                  3
                </p>
                <div className="mt-4">
                  <p className="text-base font-extrabold text-[#F0DCCB]">
                    {t("home.impact.langTitle")}
                  </p>
                  <p className="mt-1 text-xs font-medium leading-relaxed text-[#F0DCCB]/90">
                    {t("home.impact.langBody")}
                  </p>
                </div>
              </div>

              {/* Row 3, Col 1: Empty Pink Space */}
              <div className="hidden md:block" aria-hidden="true" />

              {/* Row 3, Col 2: Bottom Vertical Cream Block */}
              <div className="flex flex-col justify-between bg-[#F0DCCB] p-7 sm:p-9">
                <p className="text-2xl font-black tracking-tight text-[#078673] sm:text-3xl">
                  SHA-256
                </p>
                <div className="mt-4">
                  <p className="text-base font-extrabold text-[#1F181B]">
                    {t("home.impact.vaultTitle")}
                  </p>
                  <p className="mt-1 text-xs font-medium leading-relaxed text-[#5A4B50]">
                    {t("home.impact.vaultBody")}
                  </p>
                </div>
              </div>

              {/* Row 3, Col 3: Empty Pink Space */}
              <div className="hidden md:block" aria-hidden="true" />
            </div>
          </div>
        </section>

        {/* ------------------------------------------------------------
            SECTION 6: FOOTER — Giant ZAGOL Watermark + 5 Columns + Bottom Ticker
            (Exact match to Screenshot 5)
           ------------------------------------------------------------ */}
        <footer className="overflow-hidden pt-16 pb-10 sm:pt-24 sm:pb-12">
          <div className="mx-auto max-w-[1440px]">
            {/* Giant Full-Bleed ZAGOL Display Text (#F0DCCB3B) */}
            <div
              aria-hidden="true"
              className="pointer-events-none select-none overflow-hidden text-center"
            >
              <p className="w-full text-center font-black uppercase leading-[0.84] tracking-[0.04em] text-[#F0DCCB3B] text-[clamp(5.4rem,22.8vw,21.5rem)]">
                ZAGOL
              </p>
            </div>

            {/* 5-Column Vertical Navigation Links in #F0DCCB */}
            <div className="mt-10 grid grid-cols-2 gap-x-6 gap-y-8 px-6 sm:mt-14 sm:grid-cols-3 sm:px-12 lg:grid-cols-5">
              {FOOTER_COLUMNS.map((col, colIdx) => (
                <ul key={colIdx} className="space-y-2.5">
                  {col.map((link) => (
                    <li key={link.label}>
                      {link.href.startsWith("#") ||
                      link.href.startsWith("tel:") ? (
                        <a
                          href={link.href}
                          className="text-[17px] font-bold text-[#F0DCCB] transition-opacity duration-150 hover:opacity-75 sm:text-[19px]"
                        >
                          {t(link.label, { n: link.href.replace("tel:", "") })}
                        </a>
                      ) : (
                        <Link
                          href={link.href}
                          className="text-[17px] font-bold text-[#F0DCCB] transition-opacity duration-150 hover:opacity-75 sm:text-[19px]"
                        >
                          {t(link.label, { n: link.href.replace("tel:", "") })}
                        </Link>
                      )}
                    </li>
                  ))}
                </ul>
              ))}
            </div>

            {/* Bottom Repeating Horizontal Nav Bar in #F0DCCB + Quick Exit */}
            <div className="mt-14 flex flex-wrap items-center justify-between gap-6 border-t border-[#F0DCCB]/20 px-6 pt-8 sm:mt-16 sm:px-12">
              <div className="flex flex-wrap items-center gap-x-8 gap-y-2 text-[16px] font-bold text-[#F0DCCB] sm:text-[18px]">
                <a href="#top" className="hover:opacity-75">
                  {t("home.nav.home")}
                </a>
                <a href="#impact" className="hover:opacity-75">
                  {t("home.nav.impact")}
                </a>
                <a href="#faq" className="hover:opacity-75">
                  {t("home.nav.faq")}
                </a>
                <Link href="/detector" className="hover:opacity-75">
                  {t("nav.detector")}
                </Link>
                <Link href="/privacy" className="hover:opacity-75">
                  {t("nav.privacy")}
                </Link>
                <Link href="/login" className="hover:opacity-75">
                  {t("home.nav.login")}
                </Link>
              </div>

              <button
                type="button"
                onClick={triggerQuickExit}
                className="cursor-pointer rounded-xl bg-[#078673] px-5 py-2.5 text-sm font-bold text-[#F0DCCB] transition-colors hover:bg-[#056B5B]"
              >
                {t("home.footer.quickExit")}
              </button>
            </div>
          </div>
        </footer>
      </div>
    </div>
  );
}
