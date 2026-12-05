"use client";

import { useEffect, useState } from "react";
import {
  loadHelplines,
  loadTemplates,
  templateText,
  type HelplineEntry,
  type TemplatePack,
} from "@/lib/content";
import { useLocale } from "./useLocale";

/** Helplines and human-written guidance templates from the offline content pack. */
export function useContent() {
  const { locale } = useLocale();
  const [helplines, setHelplines] = useState<HelplineEntry[]>([]);
  const [templates, setTemplates] = useState<TemplatePack>({});
  const [english, setEnglish] = useState<TemplatePack>({});

  useEffect(() => {
    let active = true;
    loadHelplines()
      .then((rows) => active && setHelplines(rows))
      .catch(() => undefined);
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    let active = true;
    Promise.all([
      loadTemplates(locale).catch(() => ({})),
      loadTemplates("en").catch(() => ({})),
    ]).then(([primary, en]) => {
      if (!active) return;
      setTemplates(primary);
      setEnglish(en);
    });
    return () => {
      active = false;
    };
  }, [locale]);

  return {
    helplines,
    template: (namespace: string, key: string) =>
      templateText(templates, english, namespace, key),
  };
}
