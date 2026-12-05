import { AdminOrgProvider } from "@/components/admin/AdminOrgContext";
import { AdminDashboardShell } from "@/components/layout";

export default function AdminLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <AdminOrgProvider>
      <AdminDashboardShell>{children}</AdminDashboardShell>
    </AdminOrgProvider>
  );
}
