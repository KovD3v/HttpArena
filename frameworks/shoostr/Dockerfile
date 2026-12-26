FROM maven:3.9-eclipse-temurin-25 AS build
WORKDIR /app
COPY pom.xml .
RUN mvn -B -q dependency:go-offline
COPY src ./src
RUN mvn -B -q package

FROM eclipse-temurin:25-jre
WORKDIR /app
COPY --from=build /app/target/lib ./lib
COPY --from=build /app/target/shoostr-httparena.jar app.jar
EXPOSE 8080 8081 8082 8443
ENTRYPOINT ["java", "-cp", "app.jar:lib/*", "httparena.Main"]
