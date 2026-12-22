# Copyright (c) 2018, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt


import json
from datetime import datetime, timedelta

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import (
	add_days,
	cint,
	date_diff,
	flt,
	format_date,
	get_datetime,
	get_link_to_form,
	get_time,
	getdate,
)

from erpnext.setup.doctype.employee.employee import is_holiday

import hrms
from hrms.hr.doctype.attendance.attendance import evaluate_shift_rules
from hrms.hr.doctype.employee_checkin.employee_checkin import is_short_hours
from hrms.hr.doctype.shift_assignment.shift_assignment import get_employee_shift
from hrms.hr.utils import validate_active_employee, validate_dates


class OverlappingAttendanceRequestError(frappe.ValidationError):
	pass


class AttendanceRequest(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		amended_from: DF.Link | None
		cancellation_reason: DF.SmallText | None
		cancellation_status: DF.Literal["", "Pending", "Approved", "Rejected"]
		company: DF.Link
		department: DF.Link | None
		employee: DF.Link
		employee_name: DF.Data | None
		explanation: DF.SmallText | None
		from_date: DF.Date
		from_time: DF.Time | None
		half_day: DF.Check
		half_day_date: DF.Date | None
		include_holidays: DF.Check
		previous_attendance: DF.SmallText | None
		reason: DF.Literal["Work From Home", "On Duty"]
		shift: DF.Link | None
		to_date: DF.Date
		to_time: DF.Time | None
	# end: auto-generated types

	def validate(self):
		validate_active_employee(self.employee)
		validate_dates(self, self.from_date, self.to_date, False)
		self.validate_times()
		self.validate_shifts()
		self.validate_half_day()
		self.validate_request_overlap()
		self.validate_no_attendance_to_create()

	def is_time_request(self) -> bool:
		return bool(self.from_time and self.to_time)

	def validate_times(self):
		if not (self.from_time or self.to_time):
			return

		if not self.is_time_request():
			frappe.throw(_("Please set both From Time and To Time"))
		if getdate(self.from_date) != getdate(self.to_date):
			frappe.throw(_("A request with From Time and To Time can only be for a single day"))

		self.half_day = 0
		self.half_day_date = None

		if not self.shift:
			# open-ended shift assignments are not picked up by validate_shifts
			self.shift = frappe.db.get_value(
				"Attendance",
				{"employee": self.employee, "attendance_date": self.from_date, "docstatus": 1},
				"shift",
			) or get_employee_shift(self.employee, get_datetime(f"{self.from_date} {self.from_time}"), True).get(
				"shift_type", {}
			).get("name")

		if get_time(self.to_time) <= get_time(self.from_time) and not self.is_overnight_shift():
			frappe.throw(_("To Time must be after From Time"))

	def is_overnight_shift(self) -> bool:
		if not self.shift:
			return False
		start, end = frappe.db.get_value("Shift Type", self.shift, ["start_time", "end_time"])
		return end <= start

	def validate_half_day(self):
		if self.half_day:
			if not getdate(self.from_date) <= getdate(self.half_day_date) <= getdate(self.to_date):
				frappe.throw(_("Half day date should be in between from date and to date"))

	def validate_no_attendance_to_create(self):
		attendance_warnings = self.get_attendance_warnings()
		attendance_request_days = date_diff(self.to_date, self.from_date) + 1
		if len(attendance_warnings) == attendance_request_days and not any(
			warning["action"] == "Overwrite" for warning in attendance_warnings
		):
			message_table = [[_("Date"), _("Reason"), _("Action")]]
			for warning in attendance_warnings:
				message_table.append(
					[
						format_date(warning["date"]),
						_(warning["reason"]),
						_(warning["action"]),
					]
				)
			frappe.msgprint(
				title=_("No attendance records to create due to following reasons"),
				msg=message_table,
				as_table=True,
				raise_exception=True,
			)

	def validate_shifts(self):
		# Shift should be mentioned if employee has a shift assignment
		shifts = self.get_active_shifts()
		if shifts and not self.shift:
			if len(shifts) == 1:
				self.shift = shifts[0]
			else:
				frappe.throw(
					_(
						"There are multiple shifts assigned to the employee for the same period. Please mention the shift"
					)
				)

	def get_active_shifts(self):
		# Attendance requests are typically posted after the shift period for corrections.
		# Expired shift assignments are auto-marked Inactive, but should still be considered
		# here so that the shift is auto-fetched for backdated requests.
		shifts = frappe.get_all(
			"Shift Assignment",
			filters={
				"docstatus": 1,
				"employee": self.employee,
				"start_date": ("<=", self.from_date),
				"end_date": (">=", self.to_date),
			},
			pluck="shift_type",
		)

		return list(set(shifts))

	def validate_request_overlap(self):
		if not self.name:
			self.name = "New Attendance Request"

		Request = frappe.qb.DocType("Attendance Request")
		query = (
			frappe.qb.from_(Request)
			.select(Request.name)
			.where(
				(Request.employee == self.employee)
				& (Request.docstatus < 2)
				& (Request.name != self.name)
				& (self.to_date >= Request.from_date)
				& (self.from_date <= Request.to_date)
			)
		)

		if self.shift:
			query = query.where(Request.shift == self.shift)

		overlapping_request = query.run(as_dict=True)

		if overlapping_request:
			self.throw_overlap_error(overlapping_request[0].name)

	def throw_overlap_error(self, overlapping_request: str):
		msg = _("Employee {0} already has an Attendance Request {1} that overlaps with this period").format(
			frappe.bold(self.employee),
			get_link_to_form("Attendance Request", overlapping_request),
		)

		frappe.throw(msg, title=_("Overlapping Attendance Request"), exc=OverlappingAttendanceRequestError)

	def on_submit(self):
		self.create_attendance_records()

	def on_cancel(self):
		self.restore_previous_attendance()
		attendance_list = frappe.get_all(
			"Attendance", {"employee": self.employee, "attendance_request": self.name, "docstatus": 1}
		)
		if attendance_list:
			for attendance in attendance_list:
				attendance_obj = frappe.get_doc("Attendance", attendance["name"])
				attendance_obj.cancel()

	def create_attendance_records(self):
		request_days = date_diff(self.to_date, self.from_date) + 1
		for day in range(request_days):
			attendance_date = add_days(self.from_date, day)
			if self.should_mark_attendance(attendance_date):
				self.create_or_update_attendance(attendance_date)

	def create_or_update_attendance(self, date: str):
		doc = self.get_attendance_doc(date)
		if self.is_time_request():
			self.apply_requested_time(date, doc)
			return

		status = self.get_attendance_status(date)

		if doc:
			# update existing attendance, change the status
			old_status = doc.status

			if old_status != status:
				doc.db_set({"status": status, "attendance_request": self.name})
				if status == "Half Day":
					doc.db_set("half_day_status", "Absent")
					text = _(
						"Changed the status from {0} to {1} and Status for Other Half to {2} via Attendance Request"
					).format(frappe.bold(old_status), frappe.bold(status), frappe.bold("Absent"))
				else:
					text = _("Changed the status from {0} to {1} via Attendance Request").format(
						frappe.bold(old_status), frappe.bold(status)
					)
				doc.add_comment(comment_type="Info", text=text)

				frappe.msgprint(
					_("Updated status from {0} to {1} for date {2} in the attendance record {3}").format(
						frappe.bold(old_status),
						frappe.bold(status),
						frappe.bold(format_date(date)),
						get_link_to_form("Attendance", doc.name),
					),
					title=_("Attendance Updated"),
				)
			elif status == "Half Day" and doc.half_day_status == "Absent" and self.half_day:
				old_half_day_status = doc.half_day_status
				doc.db_set({"half_day_status": "Present", "attendance_request": self.name})
				text = _(
					"Changed the Status for Other Half from {0} to {1} via Attendance Request as the status is Half Day"
				).format(frappe.bold(old_half_day_status), frappe.bold("Present"))
				doc.add_comment(comment_type="Info", text=text)

				frappe.msgprint(
					_(
						"Updated Status for Other Half from {0} to {1} for date {2} in the attendance record {3}"
					).format(
						frappe.bold(old_half_day_status),
						frappe.bold("Present"),
						frappe.bold(format_date(date)),
						get_link_to_form("Attendance", doc.name),
					),
					title=_("Attendance Updated"),
				)
		else:
			# submit a new attendance record
			doc = frappe.new_doc("Attendance")
			doc.employee = self.employee
			doc.attendance_date = date
			doc.shift = self.shift
			doc.company = self.company
			doc.attendance_request = self.name
			doc.status = status
			doc.half_day_status = "Absent" if status == "Half Day" else None
			doc.insert(ignore_permissions=True)
			doc.submit()

	def apply_requested_time(self, date: str, doc: Document | None):
		"""Add the requested time to the day's attendance and re-evaluate status and marks."""
		day = datetime.combine(getdate(date), datetime.min.time())
		requested_in = datetime.combine(day.date(), get_time(self.from_time))
		requested_out = datetime.combine(day.date(), get_time(self.to_time))
		if requested_out <= requested_in:
			requested_out += timedelta(days=1)
		requested_hours = (requested_out - requested_in).total_seconds() / 3600

		if not doc and frappe.db.exists(
			"Employee Checkin",
			{"employee": self.employee, "time": ("between", [date, date]), "skip_auto_attendance": 0},
		):
			# creating it now would leave the day's check-ins out of attendance
			frappe.throw(
				_("Attendance for {0} is not marked yet. Submit this request after the shift has been processed.").format(
					frappe.bold(format_date(date))
				)
			)

		in_time, out_time = requested_in, requested_out
		hours = requested_hours
		if doc:
			hours += flt(doc.working_hours)
			if doc.in_time and doc.out_time:
				# do not count time that is already part of the worked period twice
				overlap = min(requested_out, doc.out_time) - max(requested_in, doc.in_time)
				hours -= max(overlap.total_seconds(), 0) / 3600
			elif doc.in_time and not doc.out_time:
				# missing clock-out: the request closes the session opened by the clock-in
				hours = (max(requested_out, doc.in_time) - doc.in_time).total_seconds() / 3600
			in_time = min(requested_in, doc.in_time or requested_in)
			out_time = max(requested_out, doc.out_time or requested_out)

		values = {
			"in_time": in_time,
			"out_time": out_time,
			"working_hours": round(hours, 2),
			"status": "Work From Home" if self.reason == "Work From Home" else "Present",
			"late_entry": 0,
			"early_exit": 0,
			"short_hours": cint(is_short_hours(self.shift, round(hours, 2))),
			"half_day_status": None,
		}
		if self.shift:
			values.update(evaluate_shift_rules(self.shift, day, in_time, out_time, values["working_hours"]))

		if doc:
			fields = [*values, "name"]
			previous = {field: doc.get(field) for field in fields}
			self.db_set("previous_attendance", json.dumps(previous, default=str), update_modified=False)
			# not linked via attendance_request: Cancel would then offer to cancel this attendance too
			doc.db_set(values)
			doc.add_comment(
				comment_type="Info",
				text=_("Added {0} to {1} via Attendance Request {2}").format(self.from_time, self.to_time, self.name),
			)
		else:
			doc = frappe.new_doc("Attendance")
			doc.update(values)
			doc.update(
				{
					"employee": self.employee,
					"attendance_date": date,
					"shift": self.shift,
					"company": self.company,
					"attendance_request": self.name,
				}
			)
			doc.insert(ignore_permissions=True)
			doc.submit()

	def restore_previous_attendance(self):
		"""Put an attendance changed by a time request back to how it was, instead of cancelling it."""
		if not self.previous_attendance:
			return

		previous = json.loads(self.previous_attendance)
		name = previous.pop("name")
		if frappe.db.get_value("Attendance", name, "docstatus") == 1:
			doc = frappe.get_doc("Attendance", name)
			doc.db_set(previous)
			doc.add_comment(comment_type="Info", text=_("Restored as the Attendance Request was cancelled"))

	def should_mark_attendance(self, attendance_date: str) -> bool:
		# Check if attendance_date is a holiday
		if not self.include_holidays and is_holiday(self.employee, attendance_date):
			frappe.msgprint(
				_("Attendance not submitted for {0} as it is a Holiday.").format(
					frappe.bold(format_date(attendance_date))
				)
			)
			return False

		# Check if employee is on leave
		if self.has_leave_record(attendance_date):
			frappe.msgprint(
				_("Attendance not submitted for {0} as {1} is on leave.").format(
					frappe.bold(format_date(attendance_date)), frappe.bold(self.employee)
				)
			)
			return False

		return True

	def has_leave_record(self, attendance_date: str) -> str | None:
		leaves = frappe.get_all(
			"Leave Application",
			filters={
				"employee": self.employee,
				"docstatus": 1,
				"from_date": ("<=", attendance_date),
				"to_date": (">=", attendance_date),
				"status": "Approved",
			},
			fields=["name", "half_day", "half_day_date"],
		)

		if self.half_day and self.half_day_date and getdate(self.half_day_date) == getdate(attendance_date):
			half_day_leaves = [
				leave
				for leave in leaves
				if leave.half_day
				and leave.half_day_date
				and getdate(leave.half_day_date) == getdate(attendance_date)
			]
			# a single half day leave on this date leaves the other half for the request to mark
			if len(half_day_leaves) == 1:
				leaves.remove(half_day_leaves[0])

		return leaves[0].name if leaves else None

	def get_attendance_doc(self, attendance_date: str) -> str | None:
		attendance = frappe.db.exists(
			"Attendance",
			{
				"employee": self.employee,
				"attendance_date": attendance_date,
				"docstatus": ("!=", 2),
				"shift": self.shift,
			},
		)
		return frappe.get_doc("Attendance", attendance) if attendance else None

	def get_attendance_status(self, attendance_date: str) -> str:
		if self.half_day and date_diff(getdate(self.half_day_date), getdate(attendance_date)) == 0:
			return "Half Day"
		elif self.reason == "Work From Home":
			return "Work From Home"
		else:
			return "Present"

	def status_unchanged(self, attendance_date):
		new_status = self.get_attendance_status(attendance_date)
		attendance_doc = self.get_attendance_doc(attendance_date)
		if attendance_doc and attendance_doc.status == new_status:
			if new_status == "Half Day" and self.half_day and attendance_doc.half_day_status == "Absent":
				return False
			return True
		return False

	def on_update(self):
		self.publish_update()

	def after_delete(self):
		self.publish_update()

	def publish_update(self):
		employee_user = frappe.db.get_value("Employee", self.employee, "user_id", cache=True)
		hrms.refetch_resource("hrms:my_attendance_requests", employee_user)
		hrms.refetch_resource("hrms:team_attendance_requests")

	@frappe.whitelist()
	def get_attendance_warnings(self) -> list:
		attendance_warnings = []
		request_days = date_diff(self.to_date, self.from_date) + 1

		for day in range(request_days):
			attendance_date = add_days(self.from_date, day)
			if not self.include_holidays and is_holiday(self.employee, attendance_date):
				attendance_warnings.append({"date": attendance_date, "reason": "Holiday", "action": "Skip"})
			elif self.has_leave_record(attendance_date):
				attendance_warnings.append({"date": attendance_date, "reason": "On Leave", "action": "Skip"})
			elif not self.is_time_request() and self.status_unchanged(attendance_date):
				attendance_warnings.append(
					{"date": attendance_date, "reason": "Attendance status unchanged", "action": "Skip"}
				)
			else:
				attendance = self.get_attendance_doc(attendance_date)
				if attendance:
					attendance_warnings.append(
						{
							"date": attendance_date,
							"reason": "Attendance already marked",
							"record": attendance.name,
							"action": "Overwrite",
						}
					)

		return attendance_warnings


@frappe.whitelist(methods=["POST"])
def request_cancellation(name: str, reason: str) -> None:
	"""Ask HR to revoke a submitted request. Nothing changes until it is approved."""
	doc = frappe.get_doc("Attendance Request", name)
	own_employee = frappe.db.get_value("Employee", {"user_id": frappe.session.user})
	if doc.employee != own_employee:
		doc.check_permission("cancel")

	if doc.docstatus != 1 or doc.cancellation_status == "Pending":
		frappe.throw(_("Cancellation can only be requested once, for a submitted request"))
	if not (reason or "").strip():
		frappe.throw(_("Please give a reason for the cancellation"))

	doc.db_set({"cancellation_status": "Pending", "cancellation_reason": reason.strip()})
	doc.add_comment(
		comment_type="Info",
		text=_("Requested cancellation: {0}").format(frappe.utils.escape_html(reason.strip())),
	)


@frappe.whitelist(methods=["POST"])
def respond_to_cancellation(name: str, approve: str | int) -> None:
	doc = frappe.get_doc("Attendance Request", name)
	doc.check_permission("cancel")

	if doc.docstatus != 1 or doc.cancellation_status != "Pending":
		frappe.throw(_("There is no pending cancellation for this request"))
	own_employee = frappe.db.get_value("Employee", {"user_id": frappe.session.user})
	if doc.employee == own_employee and "System Manager" not in frappe.get_roles():
		frappe.throw(_("Someone else has to decide on your own cancellation"))

	if cint(approve):
		doc.db_set("cancellation_status", "Approved")
		doc.add_comment(comment_type="Info", text=_("Approved the cancellation"))
		doc.cancel()
	else:
		doc.db_set("cancellation_status", "Rejected")
		doc.add_comment(comment_type="Info", text=_("Rejected the cancellation"))


@frappe.whitelist(methods=["POST"])
def reopen_request(name: str, reason: str) -> None:
	"""Bring a cancelled request back to Submitted under the same number, and mark its attendance again."""
	doc = frappe.get_doc("Attendance Request", name)
	doc.check_permission("cancel")

	if doc.docstatus != 2:
		frappe.throw(_("Only a cancelled request can be re-opened"))
	if not (reason or "").strip():
		frappe.throw(_("Please give a reason for re-opening"))

	amended = frappe.db.get_value(
		"Attendance Request", {"amended_from": name, "docstatus": ("<", 2)}, "name"
	)
	if amended:
		frappe.throw(
			_("This request was already amended as {0}. Use that one instead.").format(
				get_link_to_form("Attendance Request", amended)
			)
		)

	validate_active_employee(doc.employee)
	# another active request for the same days would clash with this one
	doc.validate_request_overlap()

	doc.db_set({"docstatus": 1, "cancellation_status": "", "cancellation_reason": None})
	doc.reload()
	# any problem here (holiday, missing check-ins, ...) cancels the whole re-open
	doc.create_attendance_records()
	doc.add_comment(
		comment_type="Info",
		text=_("Re-opened: {0}").format(frappe.utils.escape_html(reason.strip())),
	)
	doc.publish_update()
