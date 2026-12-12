import { useState } from "react";
import { useLaunchBrowser } from "../../api/queries";
import { Button } from "../primitives/Button";
import { Dialog } from "../primitives/Dialog";
import { Input } from "../primitives/Input";
import { Select } from "../primitives/Select";
import { notify } from "../../lib/notify";

interface Props {
    open: boolean;
    onClose: () => void;
    defaultHeadless: boolean;
    defaultChannel: string | null;
}

export function LaunchDialog({ open, onClose, defaultHeadless, defaultChannel }: Props) {
    const launch = useLaunchBrowser();
    const [label, setLabel] = useState("");
    const [initialUrl, setInitialUrl] = useState("");
    const [headless, setHeadless] = useState(defaultHeadless);
    const [channel, setChannel] = useState(defaultChannel ?? "");

    const submit = async () => {
        const url = initialUrl.trim();
        if (url) {
            try {
                const parsed = new URL(url);
                if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
                    notify.error("Initial URL must use http or https.");
                    return;
                }
            } catch {
                notify.error("Initial URL is not a valid URL.");
                return;
            }
        }
        try {
            await launch.mutateAsync({
                label: label.trim() || null,
                initial_url: url || null,
                headless,
                channel: channel || null,
                profile_name: "default",
            });
            notify.success("Browser launched.");
            onClose();
        } catch (err) {
            notify.error(err instanceof Error ? err.message : "Failed to launch.");
        }
    };

    return (
        <Dialog
            open={open}
            onClose={onClose}
            title="Launch browser session"
            footer={
                <>
                    <Button variant="ghost" onClick={onClose}>Cancel</Button>
                    <Button variant="primary" onClick={submit} loading={launch.isPending}>
                        Launch
                    </Button>
                </>
            }
        >
            <div className="space-y-3 text-sm">
                <p className="text-xs text-fg-muted">
                    The browser uses a dedicated profile owned by PersonalOS. It is
                    not your everyday Chrome/Edge profile and you will need to log
                    in to sites manually.
                </p>

                <div>
                    <label className="block mb-1 font-medium">Label (optional)</label>
                    <Input
                        value={label}
                        onChange={(e) => setLabel(e.target.value)}
                        placeholder="e.g. Research task"
                    />
                </div>

                <div>
                    <label className="block mb-1 font-medium">Initial URL (optional)</label>
                    <Input
                        value={initialUrl}
                        onChange={(e) => setInitialUrl(e.target.value)}
                        placeholder="https://example.com"
                    />
                    <p className="text-xs text-fg-muted mt-1">
                        Only http and https are permitted.
                    </p>
                </div>

                <div>
                    <label className="block mb-1 font-medium">Browser channel</label>
                    <Select value={channel} onChange={(e) => setChannel(e.target.value)}>
                        <option value="">Bundled Chromium</option>
                        <option value="chrome">Installed Google Chrome</option>
                        <option value="msedge">Installed Microsoft Edge</option>
                    </Select>
                    <p className="text-xs text-fg-muted mt-1">
                        Bundled Chromium is always available. Chrome/Edge channels
                        require the corresponding browser to be installed.
                    </p>
                </div>

                <label className="flex items-center gap-2 text-xs">
                    <input
                        type="checkbox"
                        checked={headless}
                        onChange={(e) => setHeadless(e.target.checked)}
                    />
                    <span>
                        Run headless
                        <span className="text-fg-muted"> (not recommended for first-time login)</span>
                    </span>
                </label>
            </div>
        </Dialog>
    );
}