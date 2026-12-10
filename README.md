# TOU Electricity Bill for Home Assistant

This integration reports the estimated grid bill, the estimated bill without
solar or battery, and combined savings in AUD for today, yesterday, and
the current calendar month. It also provides grid import, grid export, and
household consumption in kWh for each period.

Savings equal the household-load bill minus the grid bill. Both estimates
use the same tariff and daily supply charge. The household-load estimate
receives the ZeroHero credit if it qualifies. Sensors expose the period,
energy totals, bill components, and hours with missing meter data as
attributes.

Yesterday's figures appear after the next local midnight or when the
month-to-date import can replay yesterday. On the first day of a new month,
the month-to-date import starts today and any previously saved yesterday
figures are kept.

## Install from Home Assistant Marketplace

Open **Settings > Marketplace > Add from link** and paste this public GitHub
repository URL. Connect GitHub if prompted and select **Integration** if asked
for the repository type. Open **TOU Electricity Bill** and select **Install**.

On earlier Home Assistant versions with HACS, use **HACS > Custom repositories**
to add the same URL as an **Integration**.

## Configure meters and tariff

For a new install, open **Settings > Devices & services > Add integration**
and select **TOU Electricity Bill**. For an existing YAML setup, update and
restart Home Assistant. The integration imports your YAML meter settings
if there is no existing TOU entry, and reuses the same totals and entity
identifiers. You can then remove the old TOU platform block from YAML.

Open the integration under **Settings > Devices & services**, then select
**Configure** to edit the sensors, sign direction, daily charge, rates,
windows, and credit limits. Enter monetary values in AUD, so 52.8 cents is
`0.528`. Shoulder applies outside the peak and off-peak windows. Set optional
credit rates to zero to disable the credit. Credit windows can end at
midnight and must begin and end within a single billing day.

Edits apply going forward. Already accrued costs remain in the ledger.
Changes to meters or tariff settings require a complete qualifying window
under the new settings before another ZeroHero credit can be earned.
The daily supply charge is recorded once per day.

For manual installation, copy `custom_components/tou_bill` into Home
Assistant's configuration directory and restart before adding the integration.

Use separate cumulative import and export meters in Wh or kWh where possible.
Each source independently accepts a cumulative energy meter or an
instantaneous power sensor in W or kW. Use a household consumption sensor
that measures appliance load and excludes battery charging and grid export.
For a signed power sensor that reads positive for import and negative for
export, select that entity for both grid fields and enable **Reverse grid export
sign**. If its sign convention is reversed, enable **Reverse grid import
sign** instead.
Use separate counters for cumulative energy. A net energy counter cannot
recover import and export independently.

## Default tariff

| Component | Local time every day | Rate |
| --- | --- | --- |
| Peak import | 16:00–23:00 | 52.8¢/kWh |
| Off-peak import | 11:00–14:00 | 0¢/kWh |
| Shoulder import | 14:00–16:00 and 23:00–11:00 | 41.8¢/kWh |
| Base feed-in | 16:00–23:00 | 2¢/kWh |
| Base feed-in | 23:00–16:00 | 0¢/kWh |
| Super Export | 18:00–21:00 | Additional 8¢/kWh on the first 15 kWh per day |
| ZeroHero | 18:00–21:00 | $1 credit after 21:00 if window imports total under 0.09 kWh and coverage is complete |
| Daily supply | All days | $1.705/day |

Rates come from the supplied plan screenshots. The ZeroHero threshold uses
a three-hour average of under 0.03 kWh per hour, based on
[GloBird's ZeroHero plan description](https://www.globirdenergy.com.au/energy-saver/zerohero/).

## Import from the first of the month

After configuring your meters and tariff, open **Developer Tools > Actions**,
select **TOU Electricity Bill: Import month-to-date history** and perform the
action. Imports use Recorder's raw state history for the three selected
entities, from local midnight on the first of this month. The action rebuilds
today's and this month's totals under your current tariff. Running it again
replaces those estimates, so it does not count any usage twice.

By default, the import leaves existing estimates in place if Recorder is
missing part of a meter's history. To rebuild anyway with the available data,
enable **Allow incomplete history**. Missing intervals contribute no usage
or export, and days with insufficient evening coverage do not earn the
ZeroHero credit. The supply charge is included for each elapsed day.
The action reports coverage for each meter. Recorder retains raw history
for 10 days by default. If older raw states were purged, they cannot be
reconstructed by this action from the long-term statistics database.

Historical power is held until the next recorded state change. Cumulative
energy deltas are allocated over the interval where they were measured.
Counter resets and energy readings more than 15 minutes apart are treated
as gaps.

## Estimate coverage

Estimates start after installation and use Home Assistant's configured time
zone. The monthly sensor follows calendar months.
The integration saves its current daily and monthly totals across restarts.
It samples every 15 seconds. Cumulative energy deltas that span a tariff
boundary are allocated by elapsed time. Power readings are held between
samples. Invalid readings, falling energy counters, power intervals longer
than two minutes and any intervals longer than fifteen minutes contribute to
the missing-hours attribute. Compare a full period with the retailer's meter
data before relying on the estimate.
