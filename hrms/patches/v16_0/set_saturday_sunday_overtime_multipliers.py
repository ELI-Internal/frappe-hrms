import frappe


def execute():
	"""Saturday and Sunday rates replace the single weekend rate"""
	frappe.reload_doc("hr", "doctype", "overtime_type")

	for row in frappe.get_all(
		"Overtime Type",
		filters={"applicable_for_weekend": 1},
		fields=["name", "weekend_multiplier", "saturday_multiplier", "sunday_multiplier"],
	):
		frappe.db.set_value(
			"Overtime Type",
			row.name,
			{
				"saturday_multiplier": row.saturday_multiplier or row.weekend_multiplier,
				"sunday_multiplier": row.sunday_multiplier or row.weekend_multiplier,
			},
		)
