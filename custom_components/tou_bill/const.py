"""Default tariff values in local time and Australian dollars."""
DOMAIN = "tou_bill"
ROLES = ("grid_import", "grid_export", "home")
WINDOWS = ("peak", "offpeak", "feed_in", "super_export", "zerohero")
DEFAULTS = {
    "reverse_import": False,
    "reverse_export": False,
    "peak_start": "16:00:00",
    "peak_end": "23:00:00",
    "offpeak_start": "11:00:00",
    "offpeak_end": "14:00:00",
    "feed_in_start": "16:00:00",
    "feed_in_end": "23:00:00",
    "super_export_start": "18:00:00",
    "super_export_end": "21:00:00",
    "zerohero_start": "18:00:00",
    "zerohero_end": "21:00:00",
    "peak_rate": .528,
    "offpeak_rate": 0.,
    "shoulder_rate": .418,
    "feed_in_rate": .02,
    "other_feed_in_rate": 0.,
    "super_export_rate": .08,
    "super_export_cap": 15.,
    "zerohero_credit": 1.,
    "zerohero_limit": .03,
    "daily_supply": 1.705,
}
