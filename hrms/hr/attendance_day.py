# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

"""Check-ins and requests of employees for a day, shared by the Attendance list and Attendance Tool."""

import frappe
from frappe import _
from frappe.utils import add_days, format_time, getdate

def get_checkins(employees, date):
	"""Punches of the day. Night shift punches belong to the day the shift started."""
	logs = frappe.get_all(
		"Employee Checkin",
		filters={"employee": ("in", employees), "time": ("between", [date, add_days(date, 1)])},
		fields=["employee", "log_type", "time", "shift_start"],
		order_by="time",
	)
	result = {}
	for log in logs:
		if getdate(log.shift_start or log.time) == date:
			result.setdefault(log.employee, []).append(log)
	return result


def is_missing_punch(logs):
	# log type is optional, so a single punch or an unpaired IN/OUT both count as missing
	return len(logs) == 1 or logs[-1].log_type == "IN" or logs[0].log_type == "OUT"


def get_in_out(logs, record):
	if logs:
		first_in = logs[0].time if logs[0].log_type != "OUT" else None
		last_out = logs[-1].time if len(logs) > 1 and logs[-1].log_type != "IN" else None
		if first_in is None and len(logs) == 1:
			last_out = logs[0].time
	else:
		first_in = last_out = None

	# approved corrections are saved on Attendance, not on the punches
	if record:
		first_in = record.in_time or first_in
		last_out = record.out_time or last_out
	return first_in, last_out


def get_requests(employees, date):
	"""Leave applications and attendance requests raised for the day."""
	result = {}
	period = {"employee": ("in", employees), "from_date": ("<=", date), "to_date": (">=", date)}

	for leave in frappe.get_all(
		"Leave Application",
		filters={**period, "docstatus": ("<", 2), "status": ("in", ["Open", "Approved"])},
		fields=["employee", "leave_type", "status", "docstatus"],
	):
		state = _("Approved") if leave.docstatus == 1 else _("Pending approval")
		result.setdefault(leave.employee, []).append(
			_("Leave request ({0}): {1}").format(leave.leave_type, state)
		)

	for request in frappe.get_all(
		"Attendance Request",
		filters={**period, "docstatus": ("<", 2)},
		fields=["employee", "reason", "from_time", "to_time", "docstatus"],
	):
		reason = request.reason
		if request.from_time and request.to_time:
			times = f"{format_time(request.from_time, 'hh:mm a')} - {format_time(request.to_time, 'hh:mm a')}"
			reason = f"{reason}, {times}"
		state = _("Approved") if request.docstatus == 1 else _("Pending approval")
		result.setdefault(request.employee, []).append(
			_("Attendance request ({0}): {1}").format(reason, state)
		)

	return result
