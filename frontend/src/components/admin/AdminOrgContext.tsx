"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useState,
  type ReactNode,
} from "react";
import { listSuperOrgs, setMyOrgPublicKey, type SuperOrgRecord } from "@/lib/api";
import { getSodium, toB64u } from "@/lib/crypto";

export interface AdminMemberKeys {
  publicKey: Uint8Array;
  privateKey: Uint8Array;
  publicKeyB64u: string;
}

interface AdminOrgContextValue {
  orgId: string;
  setOrgId: (id: string) => void;
  availableOrgs: SuperOrgRecord[];
  mfaVerified: boolean;
  setMfaVerified: (v: boolean) => void;
  memberKeys: AdminMemberKeys | null;
  generateAndRegisterKey: () => Promise<string>;
}

const AdminOrgContext = createContext<AdminOrgContextValue | null>(null);

export function AdminOrgProvider({ children }: { children: ReactNode }) {
  const [orgId, setOrgId] = useState("");
  const [availableOrgs, setAvailableOrgs] = useState<SuperOrgRecord[]>([]);
  const [mfaVerified, setMfaVerified] = useState(false);
  const [memberKeys, setMemberKeys] = useState<AdminMemberKeys | null>(null);

  useEffect(() => {
    let active = true;
    Promise.resolve()
      .then(() => listSuperOrgs())
      .then((rows) => {
        if (!active) return;
        setAvailableOrgs(rows);
        if (rows.length > 0) {
          setOrgId((prev) => prev || rows[0].id);
        }
      })
      .catch(() => {
        // Non-superadmin advocates enter/select their orgId manually until backend K1 (GET /me/orgs).
      });
    return () => {
      active = false;
    };
  }, []);

  const generateAndRegisterKey = useCallback(async () => {
    if (!orgId.trim()) {
      throw new Error("Select or enter an Organisation ID first.");
    }
    const s = await getSodium();
    const kp = s.crypto_box_keypair();
    const publicKeyB64u = await toB64u(kp.publicKey);
    await setMyOrgPublicKey(orgId.trim(), { public_key: publicKeyB64u });
    setMemberKeys({
      publicKey: kp.publicKey,
      privateKey: kp.privateKey,
      publicKeyB64u,
    });
    return publicKeyB64u;
  }, [orgId]);

  return (
    <AdminOrgContext.Provider
      value={{
        orgId,
        setOrgId,
        availableOrgs,
        mfaVerified,
        setMfaVerified,
        memberKeys,
        generateAndRegisterKey,
      }}
    >
      {children}
    </AdminOrgContext.Provider>
  );
}

export function useAdminOrg(): AdminOrgContextValue {
  const ctx = useContext(AdminOrgContext);
  if (!ctx) throw new Error("useAdminOrg must be used within AdminOrgProvider");
  return ctx;
}
