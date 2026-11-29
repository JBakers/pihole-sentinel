# Notifications

The monitor can tell you when a failover happens and when things are back to
normal. Notifications are sent by the monitor, not by the Pi-holes, and use
public DNS servers (1.1.1.1 and 8.8.8.8) so they still arrive when every
Pi-hole is down.

## Set up

1. Open the dashboard and click the gear icon to go to **Settings**.
2. Fill in one or more services:

   | Service        | What you need                                               |
   | -------------- | ----------------------------------------------------------- |
   | Telegram       | A bot token (from @BotFather) and your chat ID              |
   | Discord        | A channel webhook URL                                       |
   | Pushover       | Your user key and an application token                      |
   | Ntfy           | A topic name, and a server URL if you host your own         |
   | Custom webhook | Any URL that accepts a JSON `POST`                          |

3. Click **Test** next to a service to send a test message.
4. Click **Save All Settings**.

## Events

| Event    | When                                                                   | Default |
| -------- | ---------------------------------------------------------------------- | ------- |
| Failover | Another node became MASTER because the previous one failed            | on      |
| Recovery | The failed node is back, or a fault is resolved                        | on      |
| Fault    | A problem lasts longer than 60 seconds, for example FTL down          | on      |
| Startup  | The monitor service started                                            | off     |

Problems that are fixed within 60 seconds, such as a quick FTL restart, do not
send anything. Every fault message is followed by a recovery message.

## More options

- **Repeat alerts** send a reminder every 5, 10, 30 or 60 minutes while a
  failover or fault is still going on.
- **Snooze** turns all notifications off for 1, 4 or 24 hours, for example
  during maintenance.
- **Message templates** let you change the text of each message. You can use
  `{master}`, `{backup}`, `{reason}` and `{time}`.

Settings are stored on the monitor in `/opt/pihole-monitor/notify_settings.json`
(mode 600).
