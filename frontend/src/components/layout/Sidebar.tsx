import { NavLink } from "react-router-dom";
import {
  Activity,
  Bot,
  Chrome,
  Cpu,
  Database,
  FileText,
  Folder,
  KeyRound,
  Plug,
  Search,
  Settings,
  ShieldCheck,
} from "lucide-react";

import type { LucideIcon } from "lucide-react";

interface NavItem {
  to: string;
  label: string;
  icon: LucideIcon;
}

const NAV: NavItem[] = [
  { to: "/assistant", label: "Assistant", icon: Bot },
  { to: "/search", label: "Unified Search", icon: Search },
  { to: "/tasks", label: "Tasks", icon: Activity },
  { to: "/computer", label: "Computer Control", icon: Cpu },
  { to: "/browser", label: "Browser Sessions", icon: Chrome },
  { to: "/integrations", label: "Integrations", icon: Plug },
  { to: "/models", label: "Models", icon: Database },
  { to: "/knowledge", label: "Knowledge Index", icon: Folder },
  { to: "/permissions", label: "Permissions", icon: ShieldCheck },
  { to: "/audit", label: "Audit Log", icon: FileText },
  { to: "/settings", label: "Settings", icon: Settings },
];

export function Sidebar() {
  return (
    <aside className="w-60 border-r border-border bg-surface-muted flex flex-col shrink-0">
      {/* Header */}
      <div className="px-4 py-4 border-b border-border">
        <div className="flex items-center gap-2">
          <KeyRound size={18} className="text-accent" />
          <span className="font-semibold">PersonalOS AI</span>
        </div>

        <p className="text-xs text-fg-muted mt-1">
          Local-first assistant
        </p>
      </div>

      {/* Navigation */}
      <nav className="flex-1 overflow-auto p-2">
        {NAV.map(({ to, label, icon: Icon }) => (
          <NavLink
            key={to}
            to={to}
            className={({ isActive }) =>
              `flex items-center gap-2 px-3 py-2 rounded text-sm mb-0.5 ${
                isActive
                  ? "bg-accent/10 text-accent font-medium"
                  : "text-fg-muted hover:bg-surface hover:text-fg"
              }`
            }
          >
            <Icon size={16} />
            <span>{label}</span>
          </NavLink>
        ))}
      </nav>

      {/* Footer */}
      <div className="px-4 py-3 border-t border-border text-xs text-fg-muted">
        Phase 7I · Composed workflows
      </div>
    </aside>
  );
}

