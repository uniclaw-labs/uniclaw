import { NavLink } from "react-router-dom";
import {
  LayoutDashboard,
  Car,
  Server,
  ScrollText,
  Zap,
  Settings,
} from "lucide-react";

const links = [
  { to: "/", icon: LayoutDashboard, label: "Dashboard" },
  { to: "/services", icon: Server, label: "Services" },
  { to: "/providers", icon: Zap, label: "Providers" },
  { to: "/logs", icon: ScrollText, label: "Logs" },
  { to: "/settings", icon: Settings, label: "Settings" },
];

export default function Sidebar() {
  return (
    <aside className="flex w-56 flex-col border-r border-gray-800 bg-gray-900">
      <div className="flex items-center gap-2 px-5 py-5">
        <Car className="h-6 w-6 text-brand" />
        <span className="text-lg font-semibold tracking-tight">UniClaw</span>
      </div>

      <nav className="flex-1 space-y-1 px-3">
        {links.map(({ to, icon: Icon, label }) => (
          <NavLink
            key={to}
            to={to}
            end={to === "/"}
            className={({ isActive }) =>
              `flex items-center gap-3 rounded-lg px-3 py-2 text-sm font-medium transition-colors ${
                isActive
                  ? "bg-brand/10 text-brand"
                  : "text-gray-400 hover:bg-gray-800 hover:text-gray-200"
              }`
            }
          >
            <Icon className="h-4 w-4" />
            {label}
          </NavLink>
        ))}
      </nav>

      <div className="border-t border-gray-800 px-5 py-3 text-xs text-gray-500">
        v0.2.0
      </div>
    </aside>
  );
}
