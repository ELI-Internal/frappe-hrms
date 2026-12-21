// Copyright (c) 2022, Frappe Technologies Pvt. Ltd. and Contributors
// License: GNU General Public License v3. See license.txt

frappe.ui.form.on("Attendance", {
	refresh(frm) {
		if (frm.doc.__islocal && !frm.doc.attendance_date) {
			frm.set_value("attendance_date", frappe.datetime.get_today());
		}

		frm.set_query("employee", () => {
			return {
				query: "erpnext.controllers.queries.employee_query",
			};
		});

		frm.trigger("add_clock_out_button");
		frm.trigger("show_timing_info");

		if (frm.doc.docstatus === 1 && frm.doc.status === "Absent") {
			frm.add_custom_button(
				__("Attendance Request"),
				() => {
					frappe.new_doc("Attendance Request", {
						employee: frm.doc.employee,
						from_date: frm.doc.attendance_date,
						to_date: frm.doc.attendance_date,
					});
				},
				__("Create"),
			);
		}
	},

	show_timing_info(frm) {
		if (frm.doc.docstatus !== 1 || !frm.doc.in_time || !frm.doc.out_time) return;

		frappe
			.call({
				method: "hrms.hr.doctype.attendance.attendance.get_list_marks",
				args: { names: [frm.doc.name] },
			})
			.then((r) => {
				const info = r.message?.[frm.doc.name]?.info;
				if (!info) return;
				const lines = info.split("\n").map(frappe.utils.escape_html);
				frm.dashboard.set_headline(lines.join("<br>"), "red");
			});
	},

	add_clock_out_button(frm) {
		const { docstatus, status, in_time, out_time } = frm.doc;
		if (docstatus !== 1 || ["On Leave", "Work From Home"].includes(status) || !in_time) return;
		if (!frappe.perm.has_perm("Attendance", 0, "submit")) return;

		const label = out_time ? __("Correct Clock-out") : __("Add Clock-out");
		if (!out_time) {
			frm.dashboard.set_headline(__("Clock-out is missing for this day."), "orange");
		}

		const button = frm.add_custom_button(label, () => {
			frappe.prompt(
				[
					{
						fieldname: "out_time",
						fieldtype: "Datetime",
						label: __("Clock-out Time"),
						default: out_time,
						reqd: 1,
					},
					{ fieldname: "reason", fieldtype: "Small Text", label: __("Reason"), reqd: 1 },
				],
				(values) => {
					frappe
						.call({
							method: "hrms.hr.doctype.attendance.attendance.set_clock_out",
							args: { name: frm.doc.name, ...values },
							freeze: true,
						})
						.then(() => frm.reload_doc());
				},
				label,
				__("Save"),
			);
		});
		if (!out_time) button.removeClass("btn-default").addClass("btn-primary");
	},

	employee(frm) {
		if (frm.doc.employee && frm.doc.attendance_date && !frm.doc.shift) {
			frm.trigger("set_employee_shift");
		}
	},

	attendance_date(frm) {
		if (frm.doc.employee && frm.doc.attendance_date && !frm.doc.shift) {
			frm.trigger("set_employee_shift");
		}
	},

	set_employee_shift(frm) {
		if (!frm.doc.employee || !frm.doc.attendance_date) return;

		frappe.call({
			method: "hrms.hr.doctype.attendance.attendance.get_employee_shift",
			args: {
				employee: frm.doc.employee,
				for_date: frm.doc.attendance_date || frappe.datetime.get_today(),
				consider_default_shift: true,
			},
			callback(r) {
				if (r.message && !frm.doc.shift) {
					frm.set_value("shift", r.message);
				}
			},
		});
	},
});
