
import database_cli as database


def show_menu():
    print("\n================================")
    print("     ORACLE DATABASE ASSISTANT")
    print("================================")
    print("1. Test database connection")
    print("2. Show database information")
    print("3. Discover schema metadata")
    print("4. Export schema metadata")
    print("5. Generate AI schema context")
    print("6. Generate ChatGPT prompt")
    print("7. Exit")
    print("================================")


def main():

    while True:

        show_menu()

        choice = input("Enter your choice: ").strip()

        if choice == "1":
            database.test_connection()

        elif choice == "2":
            database.show_database_info()

        elif choice == "3":
            database.get_schema_metadata()

        elif choice == "4":
            database.export_schema_metadata()

        elif choice == "5":
            database.generate_ai_schema_context()

        elif choice == "6":
            database.generate_chatgpt_prompt()

        elif choice == "7":
            print("\nExiting Oracle Database Assistant.")
            break

        else:
            print("\nInvalid choice. Please try again.")


if __name__ == "__main__":
    main()
