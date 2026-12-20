import {
  ClipboardCheck,
  LayoutDashboard,
  ListChecks,
  Mail,
  Repeat,
  Settings,
  Users,
  type LucideIcon,
} from "lucide-react";

export type NavItem = { href: string; label: string; icon: LucideIcon };

/** Sidebar links. Add each page here as it is built (docs/design.md §6). */
export const NAV_ITEMS: readonly NavItem[] = [
  { href: "/dashboard", label: "Dashboard", icon: LayoutDashboard },
  { href: "/review", label: "Review", icon: ClipboardCheck },
  { href: "/clients", label: "Clients", icon: Users },
  { href: "/templates", label: "Templates", icon: ListChecks },
  { href: "/recurring", label: "Recurring", icon: Repeat },
  { href: "/outbox", label: "Outbox", icon: Mail },
  { href: "/settings", label: "Settings", icon: Settings },
];

export function isActive(pathname: string, href: string): boolean {
  return pathname === href || pathname.startsWith(`${href}/`);
}
