import frappe


def execute():
	"""The reports and charts were removed from the app, so delete them from existing sites"""
	for name in ("Employee Hours Utilization Based On Timesheet", "Project Profitability"):
		frappe.delete_doc("Report", name, ignore_missing=True, force=True)

	for name in ("Timesheet Activity Breakup", "Department wise Timesheet Hours"):
		frappe.delete_doc("Dashboard Chart", name, ignore_missing=True, force=True)
